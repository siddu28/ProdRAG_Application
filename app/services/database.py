"""Local PostgreSQL storage shared by the REST API and LangGraph."""
import os
from pathlib import Path
from contextlib import contextmanager
from uuid import uuid4

from app import runtime
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from fastapi import HTTPException

pool = ConnectionPool(
    kwargs=dict(host=os.getenv("RAG_PG_HOST", "127.0.0.1"), port=int(os.getenv("RAG_PG_PORT", "55432")),
                user="rag", dbname="enterprise_rag",
                password=os.environ["RAG_PG_PASSWORD"], autocommit=True, row_factory=dict_row,
                prepare_threshold=0),
    min_size=1, max_size=12, timeout=10, open=False,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    actor_id uuid, action text NOT NULL, resource_id uuid,
    outcome text NOT NULL CHECK (outcome IN ('allowed','denied','error')),
    http_status integer NOT NULL, details jsonb NOT NULL DEFAULT '{}', trace_id text
);
CREATE INDEX IF NOT EXISTS audit_actor ON audit_events(actor_id,id DESC);
CREATE INDEX IF NOT EXISTS audit_action ON audit_events(action,id DESC);
CREATE INDEX IF NOT EXISTS audit_time ON audit_events(created_at DESC);
CREATE TABLE IF NOT EXISTS users (
    id uuid PRIMARY KEY, username text UNIQUE NOT NULL, password_hash text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash text PRIMARY KEY, user_id uuid REFERENCES users ON DELETE CASCADE NOT NULL,
    expires_at timestamptz NOT NULL
);
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS session_id uuid NOT NULL DEFAULT gen_random_uuid();
CREATE UNIQUE INDEX IF NOT EXISTS sessions_public_id ON sessions(session_id);
CREATE TABLE IF NOT EXISTS conversations (
    id uuid PRIMARY KEY, user_id uuid REFERENCES users ON DELETE CASCADE NOT NULL,
    title text NOT NULL DEFAULT 'New chat', created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS conversations_owner ON conversations(user_id, updated_at DESC);
CREATE TABLE IF NOT EXISTS messages (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id uuid REFERENCES conversations ON DELETE CASCADE NOT NULL,
    role text NOT NULL CHECK (role IN ('user','assistant')),
    content text NOT NULL, metadata jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS messages_history ON messages(conversation_id, id);
CREATE TABLE IF NOT EXISTS browser_tickets (
    digest text PRIMARY KEY, session_hash text REFERENCES sessions ON DELETE CASCADE NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT now()+interval '60 seconds'
);
CREATE TABLE IF NOT EXISTS user_memories (
    id uuid PRIMARY KEY, user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    kind text NOT NULL CHECK(kind IN ('name','preference','fact','episode')),
    body text NOT NULL, source_thread uuid REFERENCES conversations ON DELETE SET NULL,
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE UNIQUE INDEX IF NOT EXISTS one_profile_name ON user_memories(user_id) WHERE kind='name';
CREATE INDEX IF NOT EXISTS memories_owner ON user_memories(user_id, updated_at DESC);
CREATE TABLE IF NOT EXISTS conversation_summaries (
    conversation_id uuid PRIMARY KEY REFERENCES conversations ON DELETE CASCADE,
    through_id bigint NOT NULL, summary text NOT NULL, updated_at timestamptz DEFAULT now()
);
ALTER TABLE users ADD COLUMN IF NOT EXISTS memory_version bigint NOT NULL DEFAULT 0;
ALTER TABLE users ADD COLUMN IF NOT EXISTS auto_memory boolean NOT NULL DEFAULT true;
ALTER TABLE user_memories ADD COLUMN IF NOT EXISTS automatic boolean NOT NULL DEFAULT false;
ALTER TABLE user_memories ADD COLUMN IF NOT EXISTS preference_key text;
ALTER TABLE user_memories ADD COLUMN IF NOT EXISTS episode_data jsonb;
ALTER TABLE user_memories ADD COLUMN IF NOT EXISTS source_snapshot text;
ALTER TABLE conversation_summaries ADD COLUMN IF NOT EXISTS source_snapshot text;
CREATE UNIQUE INDEX IF NOT EXISTS automatic_preferences ON user_memories(user_id, preference_key)
    WHERE preference_key IS NOT NULL;
CREATE TABLE IF NOT EXISTS documents (
    user_id uuid REFERENCES users ON DELETE CASCADE NOT NULL, filename text NOT NULL,
    chunks int NOT NULL, revision uuid NOT NULL, updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(user_id, filename)
);
CREATE OR REPLACE VIEW chat_history AS
SELECT u.username, c.id AS conversation_id, c.title, m.id AS message_id, m.role,
       m.content, m.created_at, m.metadata->>'cache' AS cache_hit
FROM messages m JOIN conversations c ON c.id=m.conversation_id JOIN users u ON u.id=c.user_id;
CREATE OR REPLACE VIEW user_conversations AS
SELECT u.id AS user_id, u.username, count(c.id) AS conversation_count,
       coalesce(jsonb_agg(jsonb_build_object(
           'id', c.id, 'title', c.title, 'created_at', c.created_at, 'updated_at', c.updated_at
       ) ORDER BY c.updated_at DESC, c.id) FILTER (WHERE c.id IS NOT NULL), '[]'::jsonb) AS conversations
FROM users u LEFT JOIN conversations c ON c.user_id=u.id
GROUP BY u.id;
CREATE OR REPLACE VIEW user_sessions AS
SELECT u.id AS user_id, u.username, count(s.user_id) AS active_session_count,
       coalesce(jsonb_agg(s.expires_at ORDER BY s.expires_at DESC)
                FILTER (WHERE s.user_id IS NOT NULL), '[]'::jsonb) AS active_expirations
FROM users u LEFT JOIN sessions s ON s.user_id=u.id AND s.expires_at>now()
GROUP BY u.id;
"""


def require_permission(db, user, permission):
    granted = db.execute("""SELECT 1 FROM user_permissions
                            WHERE user_id=%s AND permission=%s""", (user, permission)).fetchone()
    if not granted:
        raise HTTPException(403, "Your role does not allow this action.")


def start():
    pool.open(wait=True)
    with pool.connection() as db:
        db.execute(SCHEMA, prepare=False)
        catalog = Path(__file__).parents[1] / "ingestion" / "document_catalog.sql"
        db.execute(catalog.read_text(encoding="utf-8"), prepare=False)
        identities = Path(__file__).with_name("identities.sql")
        db.execute(identities.read_text(encoding="utf-8"), prepare=False)
        db.execute("DELETE FROM sessions WHERE expires_at<=now()")
        db.execute("DELETE FROM browser_tickets WHERE expires_at<=now()")


def create_thread(user_id):
    with pool.connection() as db:
        return db.execute("INSERT INTO conversations(id,user_id) VALUES(%s,%s) RETURNING id,title",
                          (uuid4(), user_id)).fetchone()


def owned(db, user_id, thread, lock=False):
    sql = "SELECT id,title FROM conversations WHERE user_id=%s AND id=%s"
    row = db.execute(sql + (" FOR UPDATE" if lock else ""), (user_id, thread)).fetchone()
    if not row:
        raise HTTPException(404, "Conversation not found.")
    return row


@contextmanager
def turn(user_id, thread):
    # Serialize turns and deletion for this conversation, including concurrent tabs.
    with pool.connection() as db, db.transaction():
        owned(db, user_id, thread, lock=True)
        yield db


def record(db, thread, question, result):
    meta = {k: v for k, v in result.items() if k not in {"question", "answer", "_cache_write"}}
    db.execute("""UPDATE conversations SET updated_at=now(),
               title=CASE WHEN NOT EXISTS (SELECT 1 FROM messages WHERE conversation_id=%s)
               THEN left(%s, 80) ELSE title END WHERE id=%s""", (thread, question, thread))
    rows = db.execute("""INSERT INTO messages(conversation_id,role,content,metadata)
               VALUES (%s,'user',%s,'{}'),(%s,'assistant',%s,%s) RETURNING id,role""",
               (thread, question, thread, result["answer"], Jsonb(meta)))
    return next(row["id"] for row in rows if row["role"] == "user")


def record_upload(db, user_id, name, count):
    db.execute("""INSERT INTO documents(user_id,filename,chunks,revision) VALUES(%s,%s,%s,%s)
               ON CONFLICT(user_id, filename) DO UPDATE SET chunks=excluded.chunks,
               revision=excluded.revision, updated_at=now()""", (user_id, name, count, uuid4()))


def uploaded(user_id, name, count):
    with pool.connection() as db:
        record_upload(db, user_id, name, count)


def revision(user_id):
    with pool.connection() as db:
        row = db.execute("SELECT revision FROM documents WHERE user_id=%s ORDER BY updated_at DESC LIMIT 1",
                         (user_id,)).fetchone()
        return str(row["revision"]) if row else ""
