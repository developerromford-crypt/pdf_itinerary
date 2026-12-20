import re
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.ai.itinerary_ai import chat_generate_or_propose_changes
from backend.database import get_db
from backend.models import ChatMessage, ChatThread
from backend.schemas import (
    ChatCreateThreadRequest,
    ChatMessageRequest,
    ChatRegenerateRequest,
    ChatRenameRequest,
)
from backend.services.itinerary_service import (
    create_itinerary_with_initial_version,
    create_new_version,
    get_itinerary_by_id,
    serialize_itinerary,
)

router = APIRouter(prefix="/api/chat", tags=["Chatbot"])


@router.get("/threads")
def list_threads(db: Session = Depends(get_db)):
    threads = db.query(ChatThread).order_by(ChatThread.updated_at.desc()).limit(50).all()
    return {
        "threads": [
            {
                "id": t.id,
                "itinerary_id": t.itinerary_id,
                "title": t.title,
                "has_pending_proposal": bool(t.pending_proposal),
                "updated_at": t.updated_at.isoformat() if t.updated_at else None,
            }
            for t in threads
        ]
    }


@router.post("/threads")
def create_thread(payload: ChatCreateThreadRequest, db: Session = Depends(get_db)):
    title = payload.title or "New Itinerary Chat"
    if payload.itinerary_id:
        itin = get_itinerary_by_id(db, payload.itinerary_id)
        if not itin:
            raise HTTPException(status_code=404, detail="Linked itinerary not found")
        title = f"Chat: {itin.title}"

    thread = ChatThread(itinerary_id=payload.itinerary_id, title=title)
    db.add(thread)
    db.commit()
    db.refresh(thread)
    return {
        "id": thread.id,
        "itinerary_id": thread.itinerary_id,
        "title": thread.title,
    }


@router.get("/threads/{thread_id}")
def get_thread(thread_id: int, db: Session = Depends(get_db)):
    thread = db.query(ChatThread).filter(ChatThread.id == thread_id).first()
    if not thread:
        raise HTTPException(status_code=404, detail="Chat thread not found")
    return {
        "id": thread.id,
        "itinerary_id": thread.itinerary_id,
        "title": thread.title,
        "pending_proposal": thread.pending_proposal,
        "messages": [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "has_proposal": bool(m.proposal_json),
                "proposal_status": m.proposal_status,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in _ordered_messages(thread)
        ],
    }


def _get_thread_or_404(db: Session, thread_id: int) -> ChatThread:
    thread = db.query(ChatThread).filter(ChatThread.id == thread_id).first()
    if not thread:
        raise HTTPException(status_code=404, detail="Chat thread not found")
    return thread


def _ordered_messages(thread: ChatThread) -> List[ChatMessage]:
    return sorted(thread.messages, key=lambda m: (m.created_at, m.id))


def _itinerary_context(db: Session, thread: ChatThread) -> Optional[Dict[str, Any]]:
    if not thread.itinerary_id:
        return None
    itin = get_itinerary_by_id(db, thread.itinerary_id)
    if not itin:
        return None
    serialized = serialize_itinerary(itin)
    ctx = serialized.get("active_version")
    if ctx:
        for key in ("title", "destination_country", "destination_cities", "num_days", "num_nights"):
            ctx[key] = serialized[key]
        # Database ids mean nothing to the AI; dropping them keeps the prompt shorter.
        for key in ("id", "validation_warnings", "created_at", "created_by", "change_summary", "is_approved"):
            ctx.pop(key, None)
    return ctx


def _reply_to(
    db: Session,
    thread: ChatThread,
    user_msg: ChatMessage,
    preferred_provider: Optional[str] = None,
    preferred_model: Optional[str] = None,
) -> Dict[str, Any]:
    """Ask the AI to answer `user_msg`, using only the conversation that came before it."""
    earlier = [m for m in _ordered_messages(thread) if m.id != user_msg.id and (m.created_at, m.id) < (user_msg.created_at, user_msg.id)]
    history = [{"role": m.role, "content": m.content} for m in earlier if m.role in ("user", "assistant")]

    result = chat_generate_or_propose_changes(
        db=db,
        user_message=user_msg.content,
        chat_history=history,
        existing_itinerary=thread.pending_proposal or _itinerary_context(db, thread),
        preferred_provider=preferred_provider,
        preferred_model=preferred_model,
    )

    proposed = result.get("proposed_itinerary")
    assistant_msg = ChatMessage(
        thread_id=thread.id,
        role="assistant",
        content=result["reply"],
        proposal_json=proposed,
        proposal_status="pending" if proposed else None,
    )
    if proposed:
        # The newest draft replaces the previous one; a plain answer keeps the current draft open.
        for m in thread.messages:
            if m.proposal_status == "pending":
                m.proposal_status = "superseded"
        thread.pending_proposal = proposed
    db.add(assistant_msg)
    db.commit()
    db.refresh(assistant_msg)

    return {
        "message": {
            "id": assistant_msg.id,
            "role": "assistant",
            "content": assistant_msg.content,
            "proposal_status": assistant_msg.proposal_status,
            "has_proposal": bool(proposed),
        },
        "pending_proposal": thread.pending_proposal,
        "ai_meta": result.get("ai_meta", {}),
    }


def _delete_messages(db: Session, thread: ChatThread, messages: List[ChatMessage]) -> None:
    """Delete messages. If the open draft is deleted, the previous draft (if any) becomes the open one again."""
    deleted_ids = {m.id for m in messages}
    had_pending = any(m.proposal_status == "pending" for m in messages)
    for m in messages:
        db.delete(m)
    if not had_pending:
        return
    thread.pending_proposal = None
    remaining = [m for m in _ordered_messages(thread) if m.id not in deleted_ids]
    for m in reversed(remaining):
        if m.proposal_status in ("accepted", "rejected"):
            break  # drafts older than a saved or rejected one are not brought back
        if m.proposal_status == "superseded" and m.proposal_json:
            m.proposal_status = "pending"
            thread.pending_proposal = m.proposal_json
            break


@router.post("/threads/{thread_id}/messages")
def send_chat_message(thread_id: int, payload: ChatMessageRequest, db: Session = Depends(get_db)):
    thread = _get_thread_or_404(db, thread_id)
    user_msg = ChatMessage(thread_id=thread.id, role="user", content=payload.message)
    db.add(user_msg)
    db.commit()
    db.refresh(thread)
    return _reply_to(db, thread, user_msg, payload.preferred_provider, payload.preferred_model)


@router.put("/threads/{thread_id}/messages/{message_id}")
def edit_chat_message(thread_id: int, message_id: int, payload: ChatMessageRequest, db: Session = Depends(get_db)):
    """Edit one of your own messages. Everything after it is removed and the AI answers the edited text."""
    thread = _get_thread_or_404(db, thread_id)
    msg = next((m for m in thread.messages if m.id == message_id), None)
    if not msg:
        raise HTTPException(status_code=404, detail="Message not found")
    if msg.role != "user":
        raise HTTPException(status_code=400, detail="Only your own messages can be edited.")
    text = payload.message.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Message cannot be empty.")

    later = [m for m in _ordered_messages(thread) if (m.created_at, m.id) > (msg.created_at, msg.id)]
    _delete_messages(db, thread, later)
    msg.content = text
    db.commit()
    db.refresh(thread)
    return _reply_to(db, thread, msg, payload.preferred_provider, payload.preferred_model)


@router.delete("/threads/{thread_id}/messages/{message_id}")
def delete_chat_message(thread_id: int, message_id: int, db: Session = Depends(get_db)):
    thread = _get_thread_or_404(db, thread_id)
    msg = next((m for m in thread.messages if m.id == message_id), None)
    if not msg:
        raise HTTPException(status_code=404, detail="Message not found")
    _delete_messages(db, thread, [msg])
    db.commit()
    return {"deleted": True, "message_id": message_id, "pending_proposal": thread.pending_proposal}


@router.post("/threads/{thread_id}/regenerate")
def regenerate_last_reply(thread_id: int, payload: Optional[ChatRegenerateRequest] = None, db: Session = Depends(get_db)):
    """Replace the AI's latest answer with a fresh one for the latest user message."""
    thread = _get_thread_or_404(db, thread_id)
    ordered = _ordered_messages(thread)
    last_user = next((m for m in reversed(ordered) if m.role == "user"), None)
    if not last_user:
        raise HTTPException(status_code=400, detail="There is no message to answer yet.")
    later = [m for m in ordered if (m.created_at, m.id) > (last_user.created_at, last_user.id)]
    _delete_messages(db, thread, later)
    db.commit()
    db.refresh(thread)
    payload = payload or ChatRegenerateRequest()
    return _reply_to(db, thread, last_user, payload.preferred_provider, payload.preferred_model)


@router.patch("/threads/{thread_id}")
def rename_thread(thread_id: int, payload: ChatRenameRequest, db: Session = Depends(get_db)):
    thread = _get_thread_or_404(db, thread_id)
    title = payload.title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="Chat name cannot be empty.")
    thread.title = title[:255]
    db.commit()
    return {"id": thread.id, "title": thread.title}


@router.delete("/threads/{thread_id}")
def delete_thread(thread_id: int, db: Session = Depends(get_db)):
    """Delete a chat and its messages. A saved itinerary created from it is kept."""
    thread = _get_thread_or_404(db, thread_id)
    db.delete(thread)
    db.commit()
    return {"deleted": True, "thread_id": thread_id}


def _count(value: Any, default: int) -> int:
    """Traveller count from AI output; falls back to the default when missing or not a number."""
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return default


@router.post("/threads/{thread_id}/accept-proposal")
def accept_proposal(thread_id: int, db: Session = Depends(get_db)):
    thread = db.query(ChatThread).filter(ChatThread.id == thread_id).first()
    if not thread or not thread.pending_proposal:
        raise HTTPException(status_code=400, detail="No pending proposal to accept.")

    proposal = thread.pending_proposal
    if thread.itinerary_id:
        updated = create_new_version(
            db=db,
            itinerary_id=thread.itinerary_id,
            update_data={
                **proposal,
                "change_summary": "Applied chatbot proposal",
                "created_by": "chatbot",
            },
        )
    else:
        dest = proposal.get("destination_country", "Europe")
        days_list = proposal.get("days", [])
        num_days = int(proposal.get("num_days") or len(days_list) or 1)
        num_nights = int(proposal.get("num_nights") if proposal.get("num_nights") is not None else max(0, num_days - 1))
        arrival = str(proposal.get("arrival_date") or "").strip()
        updated = create_itinerary_with_initial_version(
            db=db,
            customer_data={
                "name": "Chatbot enquiry",
                "adults": _count(proposal.get("adults"), 2),
                "children": _count(proposal.get("children"), 0),
                "children_ages": str(proposal.get("children_ages") or "").strip() or None,
            },
            itinerary_data={
                "destination_country": dest,
                "destination_cities": proposal.get("destination_cities"),
                "num_days": num_days,
                "num_nights": num_nights,
                "arrival_date": arrival if re.fullmatch(r"\d{4}-\d{2}-\d{2}", arrival) else None,
            },
            generated_payload=proposal,
            source="chatbot",
        )
        thread.itinerary_id = updated.id
        thread.title = f"Chat: {updated.title}"

    # Mark last pending message accepted
    for m in reversed(thread.messages):
        if m.proposal_status == "pending":
            m.proposal_status = "accepted"
            break
    thread.pending_proposal = None
    db.commit()

    return {"accepted": True, "itinerary": serialize_itinerary(updated)}


@router.post("/threads/{thread_id}/reject-proposal")
def reject_proposal(thread_id: int, db: Session = Depends(get_db)):
    thread = db.query(ChatThread).filter(ChatThread.id == thread_id).first()
    if not thread or not thread.pending_proposal:
        raise HTTPException(status_code=400, detail="No pending proposal to reject.")

    for m in reversed(thread.messages):
        if m.proposal_status == "pending":
            m.proposal_status = "rejected"
            break
    thread.pending_proposal = None
    db.commit()
    return {"rejected": True}
