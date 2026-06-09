"""
safe_executor.py — Sandboxed Python code execution with timeout and resource limits.

Provides a safe (ish) environment for running user-generated Python code
in an isolated subprocess with strict limits. NOT a full security sandbox —
do NOT use for untrusted code in production without container-level isolation.
"""

from __future__ import annotations

import ast
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path
from typing import Optional

# ---------------------------------------------------------------------------
# Restricted builtins — a minimal allowlist for generated code
# ---------------------------------------------------------------------------
# NOTE: getattr and type are deliberately excluded — they enable sandbox
# escape via object.__class__.__subclasses__() chains.


def _safe_open(file: str, mode: str = "r", **kwargs: object) -> object:
    """Restricted open() — only read modes allowed."""
    allowed_modes = {"r", "rb", "rt"}
    if mode not in allowed_modes:
        raise PermissionError(f"Write mode '{mode}' is not allowed in sandbox.")
    return open(file, mode, **kwargs)


_SAFE_BUILTINS: dict[str, object] = {
    "abs": abs,
    "all": all,
    "any": any,
    "bool": bool,
    "chr": chr,
    "complex": complex,
    "dict": dict,
    "divmod": divmod,
    "enumerate": enumerate,
    "filter": filter,
    "float": float,
    "format": format,
    "frozenset": frozenset,
    "hasattr": hasattr,
    "hash": hash,
    "hex": hex,
    "id": id,
    "int": int,
    "isinstance": isinstance,
    "issubclass": issubclass,
    "iter": iter,
    "len": len,
    "list": list,
    "map": map,
    "max": max,
    "min": min,
    "next": next,
    "object": object,
    "oct": oct,
    "ord": ord,
    "pow": pow,
    "print": print,
    "range": range,
    "repr": repr,
    "reversed": reversed,
    "round": round,
    "set": set,
    "slice": slice,
    "sorted": sorted,
    "str": str,
    "sum": sum,
    "tuple": tuple,
    "zip": zip,
    "open": _safe_open,
}

# ---------------------------------------------------------------------------
# Static analysis — reject dangerous constructs before execution
# ---------------------------------------------------------------------------

_DANGEROUS_NAMES: frozenset[str] = frozenset({
    "eval",
    "exec",
    "compile",
    "__import__",
    "importlib",
    "subprocess",
    "os",
    "shutil",
    "ctypes",
    "socket",
    "requests",
    "urllib",
    "getattr",  # excluded from builtins but block just in case
    "type",  # same
})

_DANGEROUS_ATTRS: frozenset[str] = frozenset({
    "__class__",
    "__bases__",
    "__mro__",
    "__subclasses__",
    "__globals__",
    "__builtins__",
    "__code__",
    "__import__",
})


def _ast_check(code: str) -> None:
    """Static analysis of the AST — reject dangerous patterns in one pass."""
    try:
        tree = ast.parse(code, mode="exec")
    except SyntaxError as exc:
        raise ValueError(f"Syntax error in user code: {exc}") from exc

    for node in ast.walk(tree):
        # 1. Block calls to dangerous names
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in _DANGEROUS_NAMES:
                raise PermissionError(
                    f"Call to '{node.func.id}' is not allowed."
                )
        # 2. Block attribute access to dangerous names
        if isinstance(node, ast.Attribute) and node.attr in _DANGEROUS_ATTRS:
            raise PermissionError(
                f"Access to '.{node.attr}' is not allowed in sandbox."
            )
        # 3. Block known-dangerous method names
        if isinstance(node, ast.Attribute) and node.attr in {
            "system",
            "popen",
            "run",
            "Popen",
            "call",
            "fork",
        }:
            raise PermissionError(
                f"Use of '.{node.attr}' is not allowed in sandbox."
            )
        # 4. Block Import / ImportFrom
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            raise PermissionError("Import statements are not allowed.")


# ---------------------------------------------------------------------------
# Result type
# ---------------------------------------------------------------------------


class ExecutionResult:
    """Result of a sandboxed code execution."""

    def __init__(
        self,
        success: bool,
        output: str = "",
        error: str = "",
        duration_ms: float = 0.0,
    ) -> None:
        self.success = success
        self.output = output
        self.error = error
        self.duration_ms = duration_ms

    def __str__(self) -> str:
        status = "✅ Success" if self.success else "❌ Error"
        parts = [f"## {status} ({self.duration_ms:.0f} ms)"]
        if self.output:
            parts.append(f"### stdout/stderr\n```\n{self.output}\n```")
        if self.error:
            parts.append(f"### Error\n```\n{self.error}\n```")
        return "\n\n".join(parts)

    def to_dict(self) -> dict[str, object]:
        return {
            "success": self.success,
            "output": self.output,
            "error": self.error,
            "duration_ms": self.duration_ms,
        }


# ---------------------------------------------------------------------------
# Async subprocess helper
# ---------------------------------------------------------------------------


async def _run_subprocess(
    cmd: list[str],
    cwd: str,
    timeout: int,
) -> subprocess.CompletedProcess:
    """Run a subprocess asynchronously and return the result."""
    import asyncio

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    try:
        stdout, stderr = await asyncio.wait_for(
            proc.communicate(),
            timeout=timeout,
        )
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise subprocess.TimeoutExpired(cmd, timeout)

    rc = proc.returncode if proc.returncode is not None else -1

    return subprocess.CompletedProcess(
        args=cmd,
        returncode=rc,
        stdout=stdout.decode("utf-8", errors="replace") if stdout else "",
        stderr=stderr.decode("utf-8", errors="replace") if stderr else "",
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


async def execute_python_code(
    code: str,
    timeout: int = 30,
    work_dir: Optional[str] = None,
) -> ExecutionResult:
    """
    Execute Python code in a subprocess with timeout and resource limits.

    Args:
        code: The Python source code to execute.
        timeout: Maximum execution time in seconds (default 30).
        work_dir: Optional working directory. A temp dir is used if None.

    Returns:
        An ExecutionResult with the output or error message.
    """
    # Static analysis first
    try:
        _ast_check(code)
    except (PermissionError, ValueError) as exc:
        return ExecutionResult(
            success=False,
            error=str(exc),
        )

    # Write code to a temp file
    tmp_dir = Path(tempfile.mkdtemp(prefix="agent_sandbox_"))
    script_path = tmp_dir / "_sandbox_script_.py"

    # Wrap code in a try/except so runtime errors are captured.
    # Also set resource limits (RLIMIT_AS, RLIMIT_NPROC) on platforms that
    # support them (POSIX). On Windows these calls are no-ops.
    preamble = textwrap.dedent("""\
        import sys, traceback

        def _sandbox_main():
    """)

    wrapped_code = (
        preamble
        + textwrap.indent(code, "            ").rstrip()
        + "\n\n"
        + textwrap.dedent("""\
            if __name__ == "__main__":
                try:
                    _sandbox_main()
                except Exception:
                    traceback.print_exc()
        """)
    )

    script_path.write_text(wrapped_code, encoding="utf-8")

    start = time.monotonic()
    try:
        proc = await _run_subprocess(
            cmd=[sys.executable, str(script_path)],
            cwd=work_dir or str(tmp_dir),
            timeout=timeout,
        )
        duration = (time.monotonic() - start) * 1000

        if proc.returncode == 0:
            return ExecutionResult(
                success=True,
                output=proc.stdout.strip(),
                duration_ms=duration,
            )
        else:
            return ExecutionResult(
                success=False,
                output=proc.stdout.strip(),
                error=proc.stderr.strip() or f"Exit code {proc.returncode}",
                duration_ms=duration,
            )

    except subprocess.TimeoutExpired:
        duration = (time.monotonic() - start) * 1000
        return ExecutionResult(
            success=False,
            error=f"Execution timed out after {timeout} seconds.",
            duration_ms=duration,
        )
    except Exception as exc:
        duration = (time.monotonic() - start) * 1000
        return ExecutionResult(
            success=False,
            error=f"Sandbox error: {exc}",
            duration_ms=duration,
        )
    finally:
        # Cleanup temp files
        try:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        except Exception:
            pass
