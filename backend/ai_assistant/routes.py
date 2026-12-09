from pathlib import Path
from datetime import timedelta
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ai_assistant.question_parser import clean_question
from ai_assistant.service import answer_question
from analytics.insights import relevant_insights
from analytics.service import cached_eda
from database import get_db
from llm import LLMError
from models import ChatMessage, Dataset, QualityReport, now

router = APIRouter(prefix="/datasets", tags=["assistant"])


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    conversation_id: str | None = Field(default=None, min_length=1, max_length=32)


def _cleaned_dataset(db: Session, dataset_id: str) -> tuple[Dataset, Path]:
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="Dataset not found.")
    path = Path(dataset.cleaned_parquet_path or "")
    if not dataset.cleaned_parquet_path or not path.exists():
        raise HTTPException(status_code=409, detail="Clean the dataset first, then ask questions.")
    return dataset, path


@router.post("/{dataset_id}/chat")
def chat(dataset_id: str, body: ChatRequest, db: Session = Depends(get_db)):
    _, path = _cleaned_dataset(db, dataset_id)

    try:
        question = clean_question(body.question)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if body.conversation_id == "legacy":
        raise HTTPException(status_code=422, detail="This older chat history cannot be continued. Start a new chat.")
    conversation_id = body.conversation_id or uuid4().hex

    report = (
        db.query(QualityReport)
        .filter(QualityReport.dataset_id == dataset_id, QualityReport.stage == "cleaned")
        .first()
    )
    roles = (report.report or {}).get("column_roles") if report else None

    earlier = (
        db.query(ChatMessage)
        .filter(ChatMessage.dataset_id == dataset_id, ChatMessage.conversation_id == conversation_id)
        .order_by(ChatMessage.created_at.desc())
        .limit(12)
        .all()
    )
    previous = [{"role": m.role, "content": m.content} for m in reversed(earlier)]

    try:
        payload = answer_question(path, question, roles, previous, dataset_id=dataset_id)
        # Reuse EDA results, but only show findings relevant to this question and its SQL.
        eda = cached_eda(path, dataset_id, roles, use_hints=False)
        payload["eda_insights"] = relevant_insights(eda, question, payload)
    except LLMError as exc:
        raise HTTPException(status_code=503, detail="The AI service is unavailable right now. Please try again in a moment.") from exc

    user_created_at = now()
    user_message = ChatMessage(
        dataset_id=dataset_id, conversation_id=conversation_id, role="user", content=question,
        created_at=user_created_at,
    )
    assistant = ChatMessage(
        dataset_id=dataset_id, conversation_id=conversation_id, role="assistant", content=payload["answer"],
        evidence={k: v for k, v in payload.items() if k != "answer"},
        created_at=user_created_at + timedelta(microseconds=1),
    )
    db.add(user_message)
    db.add(assistant)
    db.flush()
    db.commit()
    return {"conversation_id": conversation_id, "user_message_id": user_message.id,
            "message_id": assistant.id, **payload}


@router.get("/{dataset_id}/chat/conversations")
def chat_conversations(dataset_id: str, db: Session = Depends(get_db)):
    if db.get(Dataset, dataset_id) is None:
        raise HTTPException(status_code=404, detail="Dataset not found.")

    messages = (
        db.query(ChatMessage)
        .filter(ChatMessage.dataset_id == dataset_id)
        .order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
        .all()
    )
    grouped = {}
    for message in messages:
        conversation_id = message.conversation_id or "legacy"
        entry = grouped.setdefault(conversation_id, {
            "conversation_id": conversation_id,
            "title": "Previous chat history" if conversation_id == "legacy" else "New chat",
            "created_at": message.created_at.isoformat(),
            "updated_at": message.created_at.isoformat(),
            "message_count": 0,
        })
        entry["message_count"] += 1
        entry["updated_at"] = message.created_at.isoformat()
        if entry["title"] in ("New chat", "Previous chat history") and message.role == "user":
            entry["title"] = message.content[:72] + ("…" if len(message.content) > 72 else "")
    return sorted(grouped.values(), key=lambda item: item["updated_at"], reverse=True)


@router.get("/{dataset_id}/chat/history")
def chat_history(dataset_id: str, conversation_id: str | None = None, db: Session = Depends(get_db)):
    if db.get(Dataset, dataset_id) is None:
        raise HTTPException(status_code=404, detail="Dataset not found.")
    query = db.query(ChatMessage).filter(ChatMessage.dataset_id == dataset_id)
    if conversation_id == "legacy":
        query = query.filter(ChatMessage.conversation_id.is_(None))
    elif conversation_id:
        query = query.filter(ChatMessage.conversation_id == conversation_id)
    messages = query.order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc()).all()
    return [
        {"id": m.id, "conversation_id": m.conversation_id, "role": m.role, "content": m.content, "evidence": m.evidence,
         "created_at": m.created_at.isoformat()}
        for m in messages
    ]
