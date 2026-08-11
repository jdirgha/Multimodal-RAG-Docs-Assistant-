"""Chat ask endpoint (SSE streaming) + history."""

from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlmodel import Session, select

from app.agent.graph import run_agent_chat
from app.db.models import ChatMessage, ObservationLog
from app.db.session import get_session, run_with_retry
from app.schemas.api_models import (
    ChatHistoryItem,
    ChatRequest,
    ChatSessionSummary,
    Citation,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("")
async def chat(req: ChatRequest):
    if not req.message.strip():
        raise HTTPException(400, "message required")

    # Persist user message immediately. May race with background ingestion
    # writes on SQLite — retry off the event loop rather than 500ing.
    await asyncio.to_thread(
        run_with_retry,
        lambda s: s.add(
            ChatMessage(session_id=req.session_id, role="user", content=req.message)
        ),
    )

    async def event_stream():
        answer_parts: list[str] = []
        citations: list[dict] = []
        confidence = 0.0
        verified = True

        async for event in run_agent_chat(req.message, req.document_ids):
            et = event.get("type")
            if et == "token":
                answer_parts.append(event["text"])
            elif et == "replace":
                answer_parts = [event["text"]]
            elif et == "final":
                citations = event.get("citations", [])
                confidence = event.get("confidence", 0.0)
                verified = event.get("verified", True)
            yield f"data: {json.dumps(event)}\n\n"

        answer = "".join(answer_parts)

        def _persist(s):
            s.add(
                ChatMessage(
                    session_id=req.session_id,
                    role="assistant",
                    content=answer,
                    cited_chunk_ids=json.dumps(citations),
                    confidence=confidence,
                    verified=verified,
                )
            )
            s.add(
                ObservationLog(
                    event_type="chat",
                    session_id=req.session_id,
                    payload=json.dumps(
                        {
                            "question": req.message,
                            "answer": answer,
                            "citations": citations,
                            "confidence": confidence,
                            "verified": verified,
                        }
                    ),
                )
            )

        await asyncio.to_thread(run_with_retry, _persist)

        yield "data: {\"type\": \"done\"}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/sessions", response_model=list[ChatSessionSummary])
def list_sessions(session: Session = Depends(get_session)):
    rows = session.exec(
        select(ChatMessage).order_by(ChatMessage.created_at.asc()).limit(5000)
    ).all()

    by_session: dict[str, dict] = {}
    for r in rows:
        s = by_session.setdefault(
            r.session_id,
            {"title": None, "last_message_at": r.created_at, "message_count": 0},
        )
        s["message_count"] += 1
        if r.created_at > s["last_message_at"]:
            s["last_message_at"] = r.created_at
        if s["title"] is None and r.role == "user":
            text = r.content.strip()
            s["title"] = (text[:55] + "…") if len(text) > 55 else text

    summaries = [
        ChatSessionSummary(
            session_id=sid,
            title=s["title"] or "New conversation",
            last_message_at=s["last_message_at"],
            message_count=s["message_count"],
        )
        for sid, s in by_session.items()
    ]
    summaries.sort(key=lambda s: s.last_message_at, reverse=True)
    return summaries[:100]


@router.delete("/sessions/{session_id}", status_code=204)
def delete_session(session_id: str, session: Session = Depends(get_session)):
    for m in session.exec(
        select(ChatMessage).where(ChatMessage.session_id == session_id)
    ):
        session.delete(m)
    for o in session.exec(
        select(ObservationLog).where(ObservationLog.session_id == session_id)
    ):
        session.delete(o)
    session.commit()
    return None


@router.get("/{session_id}/history", response_model=list[ChatHistoryItem])
def chat_history(session_id: str, session: Session = Depends(get_session)):
    rows = session.exec(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.created_at.asc())
    ).all()
    out: list[ChatHistoryItem] = []
    for r in rows:
        citations = None
        if r.cited_chunk_ids:
            try:
                raw = json.loads(r.cited_chunk_ids)
                citations = [
                    Citation(**c)
                    if isinstance(c, dict)
                    else Citation(chunk_id=str(c), document_id="", page_no=None)
                    for c in raw
                ]
            except Exception:
                citations = None
        out.append(
            ChatHistoryItem(
                id=r.id,
                role=r.role,
                content=r.content,
                citations=citations,
                confidence=r.confidence,
                verified=r.verified,
                created_at=r.created_at,
            )
        )
    return out
