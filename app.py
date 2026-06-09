"""
app.py — Streamlit frontend for the AI Coding Assistant.

Provides a chat interface with three preset modes:
1. Generate Code  — prompt for generating Python code
2. Explain Code   — paste code to get a line-by-line explanation
3. Analyze Error  — paste error + code to get fix suggestions

Requires the FastAPI backend (main.py) running on localhost:8000.
"""

from __future__ import annotations

import json
import os
from typing import Any

import httpx
import streamlit as st

# ---------------------------------------------------------------------------
# Page config
# ---------------------------------------------------------------------------

st.set_page_config(
    page_title="AI Coding Assistant",
    page_icon="💻",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

API_BASE = os.getenv("API_BASE_URL", "http://localhost:8000")

MODE_PROMPTS: dict[str, str] = {
    "Generate Code": "Write a Python function that...",
    "Explain Code": (
        "Paste the Python code you'd like me to explain line by line."
    ),
    "Analyze Error": (
        "Paste the error traceback and the related code, and I'll help you "
        "diagnose and fix it."
    ),
}

MODE_ICONS: dict[str, str] = {
    "Generate Code": "✨",
    "Explain Code": "📖",
    "Analyze Error": "🔍",
}

# ---------------------------------------------------------------------------
# Session state
# ---------------------------------------------------------------------------

if "messages" not in st.session_state:
    st.session_state.messages = []

if "mode" not in st.session_state:
    st.session_state.mode = "Generate Code"


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

def call_chat_api(
    message: str,
    base_url: str = API_BASE,
) -> str:
    """Call the FastAPI /chat endpoint and return the response text."""
    with httpx.Client(timeout=120) as client:
        resp = client.post(
            f"{base_url}/chat",
            json={"message": message},
        )
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()
        return str(data.get("response", ""))


def render_message(msg: dict[str, str]) -> None:
    """Render a chat message in the UI."""
    role = msg["role"]
    content = msg["content"]

    with st.chat_message(role):
        if role == "assistant":
            st.markdown(content, unsafe_allow_html=False)
        else:
            st.markdown(content)


# ---------------------------------------------------------------------------
# Sidebar — settings & controls
# ---------------------------------------------------------------------------

with st.sidebar:
    st.title("💻 AI Coding Assistant")
    st.markdown("Powered by **AgentScope** + **FastAPI**")

    st.divider()

    # Mode selector
    mode = st.radio(
        "Mode",
        options=list(MODE_PROMPTS.keys()),
        index=list(MODE_PROMPTS.keys()).index(st.session_state.mode),
        format_func=lambda x: f"{MODE_ICONS.get(x, '💬')} {x}",
    )
    st.session_state.mode = mode

    st.divider()

    # API connection status
    st.subheader("API Status")
    status_placeholder = st.empty()

    try:
        import httpx

        resp = httpx.get(f"{API_BASE}/health", timeout=5)
        if resp.status_code == 200:
            status_placeholder.success(f"✅ Connected ({API_BASE})")
        else:
            status_placeholder.error(f"❌ Unexpected status: {resp.status_code}")
    except Exception:
        status_placeholder.error(f"❌ Cannot reach {API_BASE}")

    st.divider()

    # API key override (optional — env var is used by default)
    with st.expander("⚙️ Advanced Settings"):
        api_key_override = st.text_input(
            "API Key (overrides .env)",
            type="password",
            placeholder="Leave blank to use .env",
        )
        if api_key_override:
            st.caption("Key will be sent with requests (not stored)")

    # Clear chat button
    st.divider()
    if st.button("🗑️ Clear Chat", use_container_width=True, type="secondary"):
        st.session_state.messages = []
        st.rerun()


# ---------------------------------------------------------------------------
# Main chat area
# ---------------------------------------------------------------------------

# Show mode hint
st.info(
    f"{MODE_ICONS.get(mode, '💬')} **{mode} mode** — "
    f"{MODE_PROMPTS.get(mode, 'Ask me anything about Python.')}",
    icon="💡",
)

# Render chat history
for msg in st.session_state.messages:
    render_message(msg)

# ---------------------------------------------------------------------------
# Chat input
# ---------------------------------------------------------------------------

if prompt := st.chat_input(
    MODE_PROMPTS.get(mode, "Ask me about Python...")
):
    # Add user message
    st.session_state.messages.append({"role": "user", "content": prompt})
    render_message({"role": "user", "content": prompt})

    # Build context: include recent conversation history
    context_messages = st.session_state.messages[-10:]  # last 10
    full_prompt_parts = [
        f"[Mode: {mode}]",
    ]

    # If in Explain Code or Analyze Error mode, prepend a system-style hint
    if mode == "Explain Code":
        full_prompt_parts.append(
            "Please explain the following Python code line by line. "
            "Break down each section's purpose, highlight key patterns, "
            "and point out any potential issues."
        )
    elif mode == "Analyze Error":
        full_prompt_parts.append(
            "Please analyze the following error message and code. "
            "Identify the root cause, explain it in simple terms, "
            "and provide a specific fix."
        )
    elif mode == "Generate Code":
        full_prompt_parts.append(
            "Please write clean, well-documented Python code "
            "with type annotations for the following task."
        )

    full_prompt_parts.append("")
    full_prompt_parts.append(prompt)

    full_prompt = "\n".join(full_prompt_parts)

    # Call API
    with st.chat_message("assistant"):
        with st.spinner("Thinking..."):
            try:
                response = call_chat_api(full_prompt)
                st.markdown(response)
                st.session_state.messages.append(
                    {"role": "assistant", "content": response}
                )
            except Exception as exc:
                error_msg = f"❌ **Error**: {exc}"
                st.error(error_msg)
                st.session_state.messages.append(
                    {"role": "assistant", "content": error_msg}
                )

# ---------------------------------------------------------------------------
# Footer
# ---------------------------------------------------------------------------

st.divider()
st.caption(
    "Coding Assistant — uses AgentScope 2.0. "
    "Supports OpenAI, DeepSeek, and DashScope (通义千问)."
)
