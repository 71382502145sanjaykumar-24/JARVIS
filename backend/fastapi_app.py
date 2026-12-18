"""
JARVIS Next-Generation FastAPI Backend
Provides multi-user authentication, streaming SSE AI chat, RAG document upload/retrieval,
conversation history management, user preference memory, and live web search.
"""

import json
import sys
import threading
import datetime
from pathlib import Path
from typing import Dict, Any, Optional

from fastapi import FastAPI, HTTPException, Header, UploadFile, File, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, StreamingResponse, FileResponse
from pydantic import BaseModel

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from database.db_manager import db
from backend.auth_service import auth_service
from backend.ai_engine import ai_engine
from backend.rag_engine import rag_engine
from utils.config import config
from utils.helpers import get_system_metrics, get_current_time_str

app = FastAPI(title="JARVIS Conversational AI Platform", version="2.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Active stream cancellation events keyed by stream_id
_ACTIVE_STREAMS: Dict[str, threading.Event] = {}


# -----------------------------------------------------------------------------
# Request Models
# -----------------------------------------------------------------------------
class AuthPayload(BaseModel):
    username: str
    password: str
    email: Optional[str] = None


class ChatStreamPayload(BaseModel):
    message: str
    conversation_id: Optional[str] = None
    use_web_search: bool = False
    stream_id: Optional[str] = None
    truncate_from_id: Optional[int] = None


class PreferencesPayload(BaseModel):
    preferred_language: Optional[str] = None
    explanation_style: Optional[str] = None
    interests: Optional[str] = None
    memory_enabled: Optional[bool] = None
    custom_notes: Optional[str] = None


# -----------------------------------------------------------------------------
# Auth Helper
# -----------------------------------------------------------------------------
def _resolve_user(authorization: Optional[str]) -> Dict[str, Any]:
    """Resolves authenticated user from Bearer token, or returns guest local_default if unauthenticated."""
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
        user = auth_service.verify_token(token)
        if user:
            return user
    return {"id": "local_default", "username": "Guest"}


def _require_rate_limit(user_id: str):
    allowed, retry_after = auth_service.rate_limiter.allow(user_id)
    if not allowed:
        raise HTTPException(status_code=429, detail=f"Rate limit exceeded. Retry in {retry_after}s.")


# -----------------------------------------------------------------------------
# Static Frontend & Assets
# -----------------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
def serve_home():
    index_path = BASE_DIR / "public" / "index.html"
    if index_path.exists():
        return HTMLResponse(index_path.read_text(encoding="utf-8"))
    return HTMLResponse("<h1>JARVIS AI Platform</h1>")


@app.get("/assets/{filename}")
def serve_asset(filename: str):
    safe_name = Path(filename).name
    for folder in [BASE_DIR / "public" / "assets", BASE_DIR / "assets"]:
        target = folder / safe_name
        if target.exists() and target.is_file():
            return FileResponse(str(target))
    raise HTTPException(status_code=404, detail="Asset not found")


# -----------------------------------------------------------------------------
# Auth Endpoints
# -----------------------------------------------------------------------------
@app.post("/api/auth/register")
def register(payload: AuthPayload):
    res = auth_service.register(payload.username, payload.password, payload.email)
    if not res["success"]:
        raise HTTPException(status_code=400, detail=res["message"])
    return res


@app.post("/api/auth/login")
def login(payload: AuthPayload):
    res = auth_service.login(payload.username, payload.password)
    if not res["success"]:
        raise HTTPException(status_code=401, detail=res["message"])
    return res


@app.post("/api/auth/logout")
def logout(authorization: Optional[str] = Header(default=None)):
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
        auth_service.logout(token)
    return {"success": True}


@app.get("/api/auth/me")
def me(authorization: Optional[str] = Header(default=None)):
    user = _resolve_user(authorization)
    return {"user": user, "authenticated": user["id"] != "local_default"}


# -----------------------------------------------------------------------------
# Conversations & History (Strictly Isolated by user_id)
# -----------------------------------------------------------------------------
@app.get("/api/conversations")
def list_conversations(authorization: Optional[str] = Header(default=None)):
    user = _resolve_user(authorization)
    return {"conversations": db.list_conversations(user_id=user["id"])}


@app.post("/api/conversations")
def create_conversation(authorization: Optional[str] = Header(default=None)):
    user = _resolve_user(authorization)
    conv_id = db.create_conversation(title="New Chat", user_id=user["id"])
    return {"id": conv_id, "title": "New Chat"}


@app.get("/api/conversations/search")
def search_conversations(q: str = "", authorization: Optional[str] = Header(default=None)):
    user = _resolve_user(authorization)
    return {"results": db.search_messages(query=q, user_id=user["id"])}


@app.get("/api/conversations/{conversation_id}")
def get_conversation(conversation_id: str, authorization: Optional[str] = Header(default=None)):
    user = _resolve_user(authorization)
    owner = db.get_conversation_owner(conversation_id)
    if owner is not None and owner != user["id"]:
        raise HTTPException(status_code=403, detail="Unauthorized access to conversation.")
    return {"messages": db.get_conversation_messages(conversation_id)}


@app.delete("/api/conversations/{conversation_id}")
def delete_conversation(conversation_id: str, authorization: Optional[str] = Header(default=None)):
    user = _resolve_user(authorization)
    ok = db.delete_conversation(conversation_id, user_id=user["id"])
    if not ok:
        raise HTTPException(status_code=404, detail="Conversation not found or unauthorized.")
    return {"success": True}


@app.delete("/api/conversations")
def clear_conversations(authorization: Optional[str] = Header(default=None)):
    user = _resolve_user(authorization)
    db.clear_all_conversations(user_id=user["id"])
    return {"success": True}


# -----------------------------------------------------------------------------
# Streaming Chat & Cancellation
# -----------------------------------------------------------------------------
@app.post("/api/chat/cancel/{stream_id}")
def cancel_stream(stream_id: str):
    ev = _ACTIVE_STREAMS.get(stream_id)
    if ev:
        ev.set()
    return {"cancelled": True}


@app.post("/api/chat/stream")
def chat_stream(payload: ChatStreamPayload, authorization: Optional[str] = Header(default=None)):
    user = _resolve_user(authorization)
    _require_rate_limit(user["id"])

    msg_text = (payload.message or "").strip()
    if not msg_text:
        raise HTTPException(status_code=400, detail="Message cannot be empty.")

    conv_id = payload.conversation_id
    if not conv_id:
        title = (msg_text[:36] + "...") if len(msg_text) > 36 else msg_text
        conv_id = db.create_conversation(title=title, user_id=user["id"])
    else:
        owner = db.get_conversation_owner(conv_id)
        if owner is not None and owner != user["id"]:
            raise HTTPException(status_code=403, detail="Unauthorized access to conversation.")

    # Support Edit & Resend / Regenerate by truncating messages from truncate_from_id
    if payload.truncate_from_id is not None:
        db.delete_messages_from(conv_id, payload.truncate_from_id)

    # Save user message before streaming
    user_msg_id = db.add_message(conv_id, "user", msg_text, user_id=user["id"])

    cancel_ev = threading.Event()
    if payload.stream_id:
        _ACTIVE_STREAMS[payload.stream_id] = cancel_ev

    def event_generator():
        yield f"data: {json.dumps({'type': 'meta', 'conversation_id': conv_id, 'user_message_id': user_msg_id})}\n\n"
        full_reply = ""
        try:
            for ev in ai_engine.stream_response(
                user_message=msg_text,
                conversation_id=conv_id,
                user_id=user["id"],
                use_web_search=payload.use_web_search,
                cancel_event=cancel_ev,
            ):
                if ev["type"] == "delta":
                    full_reply += ev["content"]
                elif ev["type"] == "error":
                    full_reply = ev["content"]
                yield f"data: {json.dumps(ev)}\n\n"
        finally:
            if payload.stream_id:
                _ACTIVE_STREAMS.pop(payload.stream_id, None)
            if full_reply.strip():
                ai_msg_id = db.add_message(conv_id, "jarvis", full_reply.strip(), intent="ai_conversation", user_id=user["id"])
                yield f"data: {json.dumps({'type': 'saved', 'assistant_message_id': ai_msg_id})}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")


# -----------------------------------------------------------------------------
# Document Intelligence (RAG)
# -----------------------------------------------------------------------------
@app.post("/api/documents/upload")
async def upload_document(file: UploadFile = File(...), authorization: Optional[str] = Header(default=None)):
    user = _resolve_user(authorization)
    _require_rate_limit(user["id"])
    raw_bytes = await file.read()
    try:
        info = rag_engine.ingest_document(user_id=user["id"], filename=file.filename or "document.txt", file_bytes=raw_bytes)
        return {"success": True, "document": info}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to process document: {str(e)}")


@app.get("/api/documents")
def list_documents(authorization: Optional[str] = Header(default=None)):
    user = _resolve_user(authorization)
    return {"documents": db.list_documents(user_id=user["id"])}


@app.delete("/api/documents/{document_id}")
def delete_document(document_id: str, authorization: Optional[str] = Header(default=None)):
    user = _resolve_user(authorization)
    if not db.delete_document(document_id, user_id=user["id"]):
        raise HTTPException(status_code=404, detail="Document not found.")
    return {"success": True}


# -----------------------------------------------------------------------------
# User Preference Memory
# -----------------------------------------------------------------------------
@app.get("/api/memory/preferences")
def get_preferences(authorization: Optional[str] = Header(default=None)):
    user = _resolve_user(authorization)
    return db.get_user_preferences(user["id"])


@app.put("/api/memory/preferences")
def update_preferences(payload: PreferencesPayload, authorization: Optional[str] = Header(default=None)):
    user = _resolve_user(authorization)
    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    db.update_user_preferences(user["id"], **updates)
    return {"success": True, "preferences": db.get_user_preferences(user["id"])}


# -----------------------------------------------------------------------------
# Telemetry & AI Status
# -----------------------------------------------------------------------------
@app.get("/api/telemetry")
def telemetry():
    metrics = get_system_metrics()
    metrics["time"] = get_current_time_str()
    metrics["status"] = "online"
    return metrics


@app.get("/api/ai/status")
def ai_status():
    ok, code, msg = config.get_api_key_validation()
    return {
        "configured": ok,
        "code": code,
        "message": msg,
        "model": config.openai_model,
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.fastapi_app:app", host="127.0.0.1", port=8000, reload=False)
