from uuid import UUID
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.accounts import current_user
from app.guardrails.frameworks import issue
from app.agents.name_memory import declared_name
from app.services import database, chat_memory as memory
from app.services.retrieval.qdrant_service import client
from app.config import settings
from app.services import freshness, audit

router = APIRouter(prefix="/memories")


class AutomaticMemory(BaseModel):
    enabled: bool


@router.put("/automatic")
def automatic(setting: AutomaticMemory, user=Depends(current_user)):
    with database.pool.connection() as db:
        db.execute("UPDATE users SET auto_memory=%s WHERE id=%s", (setting.enabled, user))
    return {"enabled": setting.enabled}


class Fact(BaseModel):
    kind: Literal["name", "fact", "preference"]
    body: str = Field(min_length=1, max_length=500, pattern=r"\S")


def normalized(fact):
    if issue(fact.body):
        raise HTTPException(422, "Remove private details or conflicting instructions from memory.")
    if fact.kind == "name":
        name = declared_name("My name is " + fact.body)
        if not name:
            raise HTTPException(422, "Enter a name only.")
        return name
    return fact.body.strip()


@router.get("")
def get_all(user=Depends(current_user)):
    with database.pool.connection() as db, db.transaction():
        items = memory.load_profile(db, user)[1]
        if settings.TOKEN_INDEX:
            stamp, _ = freshness.snapshot(db, user)
            filtered = freshness.current_items(items, stamp)
            audit.annotate(hidden_episodes=len(items)-len(filtered))
            items = filtered
            for item in items:
                item["historical"] = False
                item.pop("source_snapshot", None)
        return items


@router.post("")
def create(fact: Fact, user=Depends(current_user)):
    with database.pool.connection() as db, db.transaction():
        return {"id": memory.save(db, user, fact.kind, normalized(fact))}


@router.post("/episodes/{message_id}")
def save_episode(message_id: int, user=Depends(current_user)):
    with database.pool.connection() as db, db.transaction():
        row = db.execute("""SELECT m.conversation_id, m.content, m.metadata, (SELECT content FROM messages
                WHERE conversation_id=m.conversation_id AND id<m.id AND role='user'
                ORDER BY id DESC LIMIT 1) AS question
                FROM messages m JOIN conversations c ON c.id=m.conversation_id
                WHERE m.id=%s AND c.user_id=%s AND m.role='assistant'""", (message_id, user)).fetchone()
        if not row or not row["question"]:
            raise HTTPException(404, "Answer not found.")
        if settings.TOKEN_INDEX:
            stamp, _ = freshness.snapshot(db, user)
            if row["metadata"].get("source_snapshot") != stamp:
                raise HTTPException(403, "Ask again with current sources before saving an experience.")
        if (not row["metadata"].get("sources") or row["metadata"].get("conflict")
                or issue(row["question"]) or issue(row["content"])):
            raise HTTPException(422, "Only supported document answers can be saved as experiences.")
        text = memory.episode_body(row["question"], row["content"])
        item = memory.save(db, user, "episode", text, row["conversation_id"])
        db.execute("UPDATE user_memories SET source_snapshot=%s WHERE id=%s AND user_id=%s",
                   (row["metadata"].get("source_snapshot") or "unknown", item, user))
        return {"id": item}


@router.put("/{item}")
def edit(item: UUID, fact: Fact, user=Depends(current_user)):
    with database.pool.connection() as db, db.transaction():
        updated = db.execute("""UPDATE user_memories SET body=%s, automatic=false, preference_key=NULL,
                              updated_at=clock_timestamp()
                              WHERE user_id=%s AND id=%s AND kind=%s""",
                             (normalized(fact), user, item, fact.kind))
        if not updated.rowcount:
            raise HTTPException(404, "Memory not found.")
        memory.changed(db, user)
        return {"id": item}


@router.delete("/{item}")
def forget(item: UUID, user=Depends(current_user)):
    with database.pool.connection() as db, db.transaction():
        row = db.execute("DELETE FROM user_memories WHERE id=%s AND user_id=%s RETURNING kind",
                         (item, user)).fetchone()
        if not row:
            raise HTTPException(404, "Memory not found.")
        if row["kind"] == "episode":
            client.delete(memory.EPISODES, points_selector=[str(item)])
        memory.changed(db, user)
        return {"deleted": True}
