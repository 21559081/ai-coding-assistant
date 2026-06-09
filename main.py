"""
main.py — FastAPI backend for the AI Coding Assistant.

Provides:
- POST /chat         — Send a message, receive a full response
- POST /chat/stream  — Send a message, receive a SSE streaming response
- GET  /health       — Health check
"""

from __future__ import annotations

import os
import logging
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from simple_agent import CodingAssistantAgent

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

load_dotenv()

logger = logging.getLogger("coding_assistant")

# ---------------------------------------------------------------------------
# Global agent instance (lazy-initialised)
# ---------------------------------------------------------------------------

_agent: CodingAssistantAgent | None = None


def get_agent() -> CodingAssistantAgent:
    """Return the singleton agent, creating it on first call."""
    global _agent
    if _agent is None:
        provider = os.getenv("LLM_PROVIDER", "openai")
        api_key = os.getenv(f"{provider.upper()}_API_KEY", "") or os.getenv(
            "OPENAI_API_KEY", ""
        )
        model = os.getenv("LLM_MODEL", "")
        base_url = os.getenv("OPENAI_BASE_URL")

        if not api_key:
            raise RuntimeError(
                f"No API key found for provider '{provider}'. "
                f"Set {provider.upper()}_API_KEY in .env"
            )

        logger.info(
            "Initialising CodingAssistantAgent with provider=%s model=%s",
            provider,
            model or "(default)",
        )
        _agent = CodingAssistantAgent(
            provider=provider,
            api_key=api_key,
            model=model,
            base_url=base_url,
        )
    return _agent


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, description="User input message")


class ChatResponse(BaseModel):
    response: str = Field(..., description="Assistant response")
    provider: str = Field(default="", description="LLM provider used")


class ErrorResponse(BaseModel):
    detail: str = Field(..., description="Error message")


# ---------------------------------------------------------------------------
# FastAPI lifecycle
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Startup / shutdown."""
    # Warm up the agent on startup
    try:
        get_agent()
        logger.info("Agent initialised successfully")
    except Exception as exc:
        logger.warning("Agent not initialised on startup: %s", exc)
    yield


app = FastAPI(
    title="AI Coding Assistant",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS — allow Streamlit on localhost:8501 (credentials=False with *)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@app.get("/health")
async def health() -> dict[str, str]:
    """Health check endpoint."""
    return {"status": "ok"}


@app.post(
    "/chat",
    response_model=ChatResponse,
    responses={500: {"model": ErrorResponse}},
)
async def chat(request: ChatRequest) -> ChatResponse:
    """
    Send a message to the coding assistant and receive a full response.
    """
    try:
        agent = get_agent()
        response_text = await agent.chat(request.message)
        return ChatResponse(
            response=response_text,
            provider=os.getenv("LLM_PROVIDER", "openai"),
        )
    except Exception as exc:
        logger.exception("Error in /chat")
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/chat/stream")
async def chat_stream(request: ChatRequest) -> EventSourceResponse:
    """
    Send a message and receive a SSE streaming response.
    Each event contains a 'text' data chunk.
    """
    try:
        agent = get_agent()
    except Exception as exc:
        logger.exception("Failed to initialise agent for /chat/stream")

        async def error_gen() -> AsyncGenerator[dict[str, str], None]:
            yield {"event": "error", "data": f"Agent init failed: {exc}"}

        return EventSourceResponse(error_gen())

    async def event_generator() -> AsyncGenerator[dict[str, str], None]:
        try:
            async for chunk in agent.chat_stream(request.message):
                if chunk:
                    yield {"event": "text", "data": chunk}
            yield {"event": "done", "data": ""}
        except Exception as exc:
            logger.exception("Error in /chat/stream")
            yield {"event": "error", "data": str(exc)}

    return EventSourceResponse(event_generator())


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import uvicorn

    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "8000"))

    uvicorn.run(
        "main:app",
        host=host,
        port=port,
        reload=True,
        log_level="info",
    )
