"""SQLite log of every processed email and every AI-drafted reply."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from settings import ROOT

DB_PATH = ROOT / "mailpilot.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS emails (
    id INTEGER PRIMARY KEY,
    mailbox TEXT NOT NULL,
    uid TEXT NOT NULL,
    message_id TEXT,
    sender TEXT, sender_name TEXT, subject TEXT, date TEXT, body TEXT, refs TEXT,
    category TEXT, priority TEXT, sentiment TEXT, summary TEXT, action_items TEXT,
    actions_taken TEXT,
    processed_at TEXT NOT NULL,
    UNIQUE (mailbox, uid)
);
CREATE TABLE IF NOT EXISTS drafts (
    id INTEGER PRIMARY KEY,
    email_id INTEGER NOT NULL REFERENCES emails(id),
    body TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',   -- pending | sent | discarded | auto_sent
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS confirmations (
    id INTEGER PRIMARY KEY,
    email_id INTEGER NOT NULL REFERENCES emails(id),
    mailbox TEXT NOT NULL,
    to_addr TEXT NOT NULL, to_name TEXT,
    subject TEXT NOT NULL, body TEXT NOT NULL,
    in_reply_to TEXT, refs TEXT,
    status TEXT NOT NULL DEFAULT 'queued',    -- queued | sent | failed
    error TEXT,
    created_at TEXT NOT NULL,
    sent_at TEXT
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def clear_mailbox(mailbox: str) -> None:
    """Forget everything from one mailbox (used so the demo can be re-run fresh)."""
    with db() as c:
        c.execute("DELETE FROM confirmations WHERE mailbox=?", (mailbox,))
        c.execute("DELETE FROM drafts WHERE email_id IN (SELECT id FROM emails WHERE mailbox=?)", (mailbox,))
        c.execute("DELETE FROM emails WHERE mailbox=?", (mailbox,))


def already_processed(mailbox: str, uid: str) -> bool:
    with db() as c:
        return c.execute("SELECT 1 FROM emails WHERE mailbox=? AND uid=?", (mailbox, uid)).fetchone() is not None


def save_email(mailbox: str, e, triage: dict, actions: list[str]) -> int:
    with db() as c:
        cur = c.execute(
            """INSERT OR REPLACE INTO emails (mailbox, uid, message_id, sender, sender_name, subject, date, body, refs,
               category, priority, sentiment, summary, action_items, actions_taken, processed_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (mailbox, e.key, e.message_id, e.sender, e.sender_name, e.subject, e.date, e.body, e.references,
             triage["category"], triage["priority"], triage["sentiment"], triage["summary"],
             json.dumps(triage["action_items"]), json.dumps(actions), now()),
        )
        return cur.lastrowid


def save_draft(email_id: int, body: str, status: str = "pending") -> int:
    with db() as c:
        cur = c.execute(
            "INSERT INTO drafts (email_id, body, status, created_at, updated_at) VALUES (?,?,?,?,?)",
            (email_id, body, status, now(), now()),
        )
        return cur.lastrowid


def update_draft(draft_id: int, body: str | None = None, status: str | None = None) -> None:
    with db() as c:
        if body is not None:
            c.execute("UPDATE drafts SET body=?, updated_at=? WHERE id=?", (body, now(), draft_id))
        if status is not None:
            c.execute("UPDATE drafts SET status=?, updated_at=? WHERE id=?", (status, now(), draft_id))


def recent_emails(hours: int = 24) -> list[dict]:
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="seconds")
    with db() as c:
        rows = c.execute(
            """SELECT e.*, d.id AS draft_id, d.body AS draft_body, d.status AS draft_status,
                      cf.to_addr AS conf_to, cf.status AS conf_status
               FROM emails e LEFT JOIN drafts d ON d.email_id = e.id
               LEFT JOIN confirmations cf ON cf.email_id = e.id
               WHERE e.processed_at >= ? ORDER BY
               CASE e.priority WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, e.processed_at DESC""",
            (since,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_draft(draft_id: int) -> dict | None:
    with db() as c:
        row = c.execute(
            "SELECT d.*, e.mailbox, e.uid, e.message_id, e.sender, e.sender_name, e.subject, e.refs "
            "FROM drafts d JOIN emails e ON e.id = d.email_id WHERE d.id=?",
            (draft_id,),
        ).fetchone()
        return dict(row) if row else None


# -- registration confirmations ----------------------------------------------
def recently_confirmed(mailbox: str, to_addr: str, hours: int = 24) -> bool:
    """True if this address already got (or is queued for) a confirmation recently."""
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="seconds")
    with db() as c:
        return c.execute(
            "SELECT 1 FROM confirmations WHERE mailbox=? AND to_addr=? AND status!='failed' AND created_at>=?",
            (mailbox, to_addr, since),
        ).fetchone() is not None


def queue_confirmation(email_id: int, mailbox: str, to_addr: str, to_name: str, subject: str, body: str,
                       in_reply_to: str = "", refs: str = "") -> None:
    with db() as c:
        c.execute(
            """INSERT INTO confirmations (email_id, mailbox, to_addr, to_name, subject, body, in_reply_to, refs,
               status, created_at) VALUES (?,?,?,?,?,?,?,?,'queued',?)""",
            (email_id, mailbox, to_addr, to_name, subject, body, in_reply_to, refs, now()),
        )


def queued_confirmations(mailbox: str) -> list[dict]:
    with db() as c:
        rows = c.execute("SELECT * FROM confirmations WHERE mailbox=? AND status='queued' ORDER BY id",
                         (mailbox,)).fetchall()
        return [dict(r) for r in rows]


def confirmations_sent_since(mailbox: str, hours: int = 24) -> int:
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="seconds")
    with db() as c:
        return c.execute("SELECT COUNT(*) FROM confirmations WHERE mailbox=? AND status='sent' AND sent_at>=?",
                         (mailbox, since)).fetchone()[0]


def mark_confirmation(conf_id: int, status: str, error: str = "") -> None:
    with db() as c:
        c.execute("UPDATE confirmations SET status=?, error=?, sent_at=? WHERE id=?",
                  (status, error, now() if status == "sent" else None, conf_id))


def confirmation_counts(mailbox: str | None = None, hours: int = 48) -> dict:
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="seconds")
    with db() as c:
        q = "SELECT status, COUNT(*) FROM confirmations WHERE created_at>=?"
        args: tuple = (since,)
        if mailbox:
            q += " AND mailbox=?"
            args += (mailbox,)
        return dict(c.execute(q + " GROUP BY status", args).fetchall())
