"""Chat workspace backend: a thin proxy to the Foundry hosted agent (no agent loop here).

threadlight-workspace-ui `chat` shape. The browser never holds a token: the
Container App's user-assigned managed identity calls the hosted agent's
Invocations endpoint on the Foundry project,
``{project}/agents/{agent}/endpoint/protocols/invocations?api-version=v1``, with
``"stream": false`` (the agent returns only its final answer text). The browser
keeps one ``agent_session_id`` per conversation; "New chat" starts another.

Environment: FOUNDRY_PROJECT_ENDPOINT, AGENT_NAME, AZURE_CLIENT_ID (the
workspace identity), optional AGENT_TIMEOUT_SECONDS (default 300).
"""
from __future__ import annotations

import logging
import os
import time
import uuid
from pathlib import Path

import httpx
from azure.identity.aio import DefaultAzureCredential
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

PROJECT_ENDPOINT = os.getenv("FOUNDRY_PROJECT_ENDPOINT", "").rstrip("/")
AGENT_NAME = os.getenv("AGENT_NAME", "")
TIMEOUT = float(os.getenv("AGENT_TIMEOUT_SECONDS", "300"))
STATIC = Path(__file__).resolve().parent / "static"
NO_CACHE = {"Cache-Control": "no-cache"}

log = logging.getLogger("workspace")
logging.basicConfig(level=logging.INFO)

app = FastAPI(title="Threadlight chat workspace")
# azure.identity.aio needs aiohttp at run time (requirements.txt pins it).
_credential = DefaultAzureCredential(managed_identity_client_id=os.getenv("AZURE_CLIENT_ID") or None)


class Ask(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    session_id: str = Field(default="", max_length=128, pattern=r"^[A-Za-z0-9_-]*$")


def invocations_url() -> str:
    return f"{PROJECT_ENDPOINT}/agents/{AGENT_NAME}/endpoint/protocols/invocations"


async def invoke_agent(message: str, session_id: str) -> httpx.Response:
    token = (await _credential.get_token("https://ai.azure.com/.default")).token
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        return await client.post(
            invocations_url(),
            params={"api-version": "v1", "agent_session_id": session_id},
            headers={"Authorization": f"Bearer {token}", "x-request-id": str(uuid.uuid4())},
            json={"input": message, "stream": False},
        )


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "agent": AGENT_NAME, "configured": bool(PROJECT_ENDPOINT and AGENT_NAME)}


@app.post("/api/chat")
async def chat(body: Ask) -> JSONResponse:
    if not PROJECT_ENDPOINT or not AGENT_NAME:
        raise HTTPException(503, "FOUNDRY_PROJECT_ENDPOINT and AGENT_NAME must be set")
    session_id = body.session_id or uuid.uuid4().hex
    started = time.perf_counter()
    try:
        response = await invoke_agent(body.message, session_id)
    except httpx.TimeoutException:
        log.warning("agent timeout session=%s", session_id)
        raise HTTPException(504, "the agent did not answer in time; try again")
    except httpx.HTTPError as exc:
        log.warning("agent transport error %s session=%s", type(exc).__name__, session_id)
        raise HTTPException(502, "the agent could not be reached")
    latency_ms = int((time.perf_counter() - started) * 1000)
    if response.status_code >= 400:
        log.warning("agent status=%s session=%s", response.status_code, session_id)
        raise HTTPException(502, f"the agent returned HTTP {response.status_code}")
    # Non-streaming mode sends newline heartbeats while the agent works, then the answer.
    answer = response.text.strip()
    log.info("chat session=%s latency_ms=%s", session_id, latency_ms)
    return JSONResponse({"answer": answer, "session_id": session_id, "latency_ms": latency_ms},
                        headers=NO_CACHE)


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC / "index.html", headers=NO_CACHE)


@app.middleware("http")
async def no_cache_static(request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


app.mount("/static", StaticFiles(directory=STATIC), name="static")
