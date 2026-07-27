"""
simple_agent.py — AgentScope-based AI coding assistant agent.

Provides a CodingAssistantAgent that wraps AgentScope's Agent with tools for:
- Generating Python code
- Explaining existing code
- Analyzing errors and suggesting fixes
- Executing code in a sandbox
"""

from __future__ import annotations

import os
from typing import Any, AsyncGenerator, Optional

from agentscope.agent import Agent
from agentscope.tool import FunctionTool, Toolkit, ToolResponse

from safe_executor import execute_python_code

# ---------------------------------------------------------------------------
# Agent System Prompt
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """You are CodingAssistant, an expert AI pair programmer built with AgentScope.

## Your Role
Help users write, understand, debug, and improve Python code. Be concise, precise,
and educational in your responses.

## Capabilities

### 1. Generate Code
When asked to write Python code:
- Understand the user's requirements first — ask clarifying questions if ambiguous.
- Write clean, idiomatic Python with type annotations, docstrings, and error handling.
- Follow PEP 8 and modern Python best practices (3.11+).
- After generating code, briefly explain the design decisions.
- Offer to execute the code in the sandbox if appropriate.

### 2. Explain Code
When asked to explain code:
- Present a structured, line-by-line or section-by-section breakdown.
- Explain the purpose of each block, key function signatures, and control flow.
- Highlight any potential issues, anti-patterns, or improvements.
- If the user didn't provide code but asked for an explanation, ask them to share it.

### 3. Analyze Errors
When shown an error traceback:
- Identify the root cause (not just the last line of the traceback).
- Explain why the error occurred in simple terms.
- Provide specific, actionable fix suggestions with corrected code.
- If you can, use the `execute_python` tool to verify your suggested fix.

### 4. Execute Code (Tool)
You have access to the `execute_python` tool which runs Python code in a sandbox.
- Use it *only* when the user asks you to run code or when you need to verify a fix.
- Always tell the user you are about to execute code before calling the tool.
- The sandbox has limited builtins and no network access — keep that in mind.

## Guidelines
- Use Markdown formatting in your responses (code blocks, headers, lists).
- When showing code changes, use diff-style explanations when helpful.
- If you're unsure about something, say so rather than guessing.
- Keep responses focused — don't add unnecessary commentary."""


# ---------------------------------------------------------------------------
# Tool: execute_python (sandboxed)
# ---------------------------------------------------------------------------

async def _execute_python_tool(code: str, timeout: int = 30) -> ToolResponse:
    """
    Execute Python code in a sandboxed subprocess and return the output.

    Args:
        code: The Python source code to execute.
        timeout: Maximum execution time in seconds (default 30).

    Returns:
        A ToolResponse containing the execution result.
    """
    result = await execute_python_code(code=code, timeout=timeout)
    return ToolResponse(content=str(result))


# ---------------------------------------------------------------------------
# Tool: analyze_code (static analysis helper)
# ---------------------------------------------------------------------------

def _analyze_code_tool(code: str) -> ToolResponse:
    """
    Perform basic static analysis on Python code and return issues found.

    Args:
        code: Python source code to analyze.

    Returns:
        A ToolResponse containing a report of potential issues found.
    """
    import ast
    import re

    issues: list[str] = []

    try:
        tree = ast.parse(code, mode="exec")
    except SyntaxError as exc:
        return ToolResponse(content=f"❌ **Syntax Error**: {exc}")

    # Single-pass AST walk
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            stmt_count = len(node.body)
            if stmt_count > 50:
                issues.append(
                    f"- ⚠️ Function `{node.name}` has {stmt_count} statements. "
                    f"Consider breaking it into smaller functions."
                )
        if isinstance(node, ast.ExceptHandler) and node.type is None:
            issues.append(
                "- ⚠️ Bare `except:` clause found. Use `except Exception:` "
                "to avoid catching SystemExit and KeyboardInterrupt."
            )
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            if isinstance(node.value.value, str):
                for pattern, tag in [
                    ("TODO", "TODO"),
                    ("FIXME", "FIXME"),
                    ("HACK", "HACK"),
                ]:
                    if re.search(pattern, node.value.value, re.IGNORECASE):
                        issues.append(
                            f"- 📝 `{tag}` comment found: "
                            f'"{node.value.value.strip()[:80]}"'
                        )

    if not issues:
        report = "✅ **Static analysis**: No obvious issues found."
    else:
        report = "### Static Analysis Results\n" + "\n".join(issues)

    return ToolResponse(content=report)


# ---------------------------------------------------------------------------
# Main agent class
# ---------------------------------------------------------------------------


class CodingAssistantAgent:
    """
    AI coding assistant built on AgentScope.

    Wraps an AgentScope Agent with a system prompt and tools for code
    generation, explanation, error analysis, and sandboxed execution.
    """

    def __init__(
        self,
        provider: str = "openai",
        api_key: str = "",
        model: str = "",
        base_url: Optional[str] = None,
    ) -> None:
        self._model = self._build_model(provider, api_key, model, base_url)
        self._toolkit = self._build_toolkit()
        self._agent: Agent = self._build_agent()

    # ------------------------------------------------------------------
    # Model construction
    # ------------------------------------------------------------------

    @staticmethod
    def _build_model(
        provider: str,
        api_key: str,
        model: str,
        base_url: Optional[str] = None,
    ) -> Any:
        """Build the appropriate Credential + ChatModel pair."""
        provider = provider.strip().lower()

        if provider == "openai":
            from agentscope.credential import OpenAICredential
            from agentscope.model import OpenAIChatModel

            credential = OpenAICredential(api_key=api_key)
            kwargs: dict[str, Any] = dict(
                credential=credential,
                model=model or "gpt-4o",
            )
            if base_url:
                kwargs["client_kwargs"] = {"base_url": base_url}
            return OpenAIChatModel(**kwargs)

        elif provider == "deepseek":
            from agentscope.credential import DeepSeekCredential
            from agentscope.model import DeepSeekChatModel

            return DeepSeekChatModel(
                credential=DeepSeekCredential(api_key=api_key),
                model=model or "deepseek-chat",
            )

        elif provider == "dashscope":
            from agentscope.credential import DashScopeCredential
            from agentscope.model import DashScopeChatModel

            return DashScopeChatModel(
                credential=DashScopeCredential(api_key=api_key),
                model=model or "qwen-plus",
            )

        else:
            raise ValueError(
                f"Unsupported provider '{provider}'. "
                f"Choose from: openai, deepseek, dashscope"
            )

    # ------------------------------------------------------------------
    # Toolkit construction
    # ------------------------------------------------------------------

    @staticmethod
    def _build_toolkit() -> Toolkit:
        """Register tools the agent can call."""
        execute_tool = FunctionTool(
            name="execute_python",
            description=(
                "Execute Python code in a sandboxed subprocess. "
                "Returns stdout, stderr, and execution time. "
                "The sandbox blocks imports, network access, and dangerous builtins."
            ),
            func=_execute_python_tool,
        )

        analyze_tool = FunctionTool(
            name="analyze_code",
            description=(
                "Perform static analysis on Python source code. "
                "Checks for complexity issues, bare excepts, and TODO/FIXME markers."
            ),
            func=_analyze_code_tool,
        )

        return Toolkit(tools=[execute_tool, analyze_tool])

    # ------------------------------------------------------------------
    # Agent construction
    # ------------------------------------------------------------------

    def _build_agent(self) -> Agent:
        """Create the AgentScope Agent."""
        return Agent(
            name="coding_assistant",
            system_prompt=SYSTEM_PROMPT,
            model=self._model,
            toolkit=self._toolkit,
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def chat(self, message: str) -> str:
        """
        Send a user message and receive the final assistant response.

        Args:
            message: The user's input message.

        Returns:
            The assistant's response text.
        """
        from agentscope.message import UserMsg, TextBlock

        msg = UserMsg(name="user", content=[TextBlock(text=message)])
        result = await self._agent.reply(msg)

        # Extract text content from the AssistantMsg
        if hasattr(result, "content") and isinstance(result.content, list):
            texts = [
                block.text
                for block in result.content
                if hasattr(block, "text")
            ]
            return "\n".join(texts)
        return str(result)

    async def chat_stream(
        self, message: str
    ) -> AsyncGenerator[str, None]:
        """
        Send a user message and stream the assistant response.

        Args:
            message: The user's input message.

        Yields:
            Text chunks of the assistant response as they arrive.
        """
        from agentscope.message import UserMsg, TextBlock
        from agentscope.event import TextBlockDeltaEvent

        msg = UserMsg(name="user", content=[TextBlock(text=message)])
        async for event in self._agent.reply_stream(msg):
            if isinstance(event, TextBlockDeltaEvent):
                yield event.delta

    @property
    def agent(self) -> Agent:
        """Access the underlying AgentScope Agent (for advanced use)."""
        return self._agent

    @property
    def model(self) -> Any:
        """Access the underlying model."""
        return self._model
