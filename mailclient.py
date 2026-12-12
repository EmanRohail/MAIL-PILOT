"""Mailbox access: a real IMAP/SMTP mailbox, or a demo mailbox backed by sample_emails.json."""
from __future__ import annotations

import email
import imaplib
import json
import re
import smtplib
import ssl
import time
from dataclasses import dataclass, field
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.utils import formataddr, make_msgid, parseaddr

from settings import ROOT, env

MAX_BODY_CHARS = 12000  # very long threads are cut to keep each AI call small


@dataclass
class Email:
    uid: str
    message_id: str
    sender: str
    sender_name: str
    to: str
    subject: str
    date: str
    body: str
    references: str = ""
    folder: str = "INBOX"
    extra: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        """Unique id across folders (IMAP UIDs are only unique within one folder)."""
        return f"{self.folder}/{self.uid}"


def _decode(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:
        return value


def _html_to_text(html: str) -> str:
    html = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    html = re.sub(r"(?i)<br\s*/?>|</p>|</div>", "\n", html)
    text = re.sub(r"<[^>]+>", " ", html)
    text = re.sub(r"&nbsp;", " ", text)
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n\n", text)).strip()


def _body_of(msg: email.message.Message) -> str:
    plain, html = None, None
    for part in msg.walk() if msg.is_multipart() else [msg]:
        if part.get_content_maintype() == "multipart" or part.get("Content-Disposition", "").startswith("attachment"):
            continue
        try:
            payload = part.get_payload(decode=True)
            if payload is None:
                continue
            text = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        except Exception:
            continue
        if part.get_content_type() == "text/plain" and plain is None:
            plain = text
        elif part.get_content_type() == "text/html" and html is None:
            html = text
    body = plain if plain else _html_to_text(html or "")
    return body.strip()[:MAX_BODY_CHARS]


def _quote(folder: str) -> str:
    """IMAP folder names with spaces (e.g. "[Gmail]/All Mail") must be quoted."""
    return folder if folder.startswith('"') else '"' + folder.replace('"', '\\"') + '"'


def build_reply(original: Email, body: str, from_addr: str, from_name: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((from_name, from_addr))
    msg["To"] = formataddr((original.sender_name, original.sender))
    subject = original.subject or ""
    msg["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
    msg["Message-ID"] = make_msgid()
    if original.message_id:
        msg["In-Reply-To"] = original.message_id
        msg["References"] = f"{original.references} {original.message_id}".strip()
    msg.set_content(body)
    return msg


class ImapMailbox:
    def __init__(self) -> None:
        self.address = env("EMAIL_ADDRESS", required=True)
        self.password = env("EMAIL_PASSWORD", required=True)
        self.imap_host = env("IMAP_HOST", "imap.gmail.com")
        self.imap_port = int(env("IMAP_PORT", "993"))
        self.smtp_host = env("SMTP_HOST", "smtp.gmail.com")
        self.smtp_port = int(env("SMTP_PORT", "465"))
        self.drafts_folder = env("DRAFTS_FOLDER", "[Gmail]/Drafts")
        self.conn: imaplib.IMAP4_SSL | None = None

    # -- connection -----------------------------------------------------
    def __enter__(self):
        self.conn = imaplib.IMAP4_SSL(self.imap_host, self.imap_port, ssl_context=ssl.create_default_context())
        self.conn.login(self.address, self.password)
        self.conn.select("INBOX")
        return self

    def __exit__(self, *exc):
        try:
            self.conn.logout()
        except Exception:
            pass

    # -- reading --------------------------------------------------------
    def fetch(self, folder: str, limit: int, only_unread: bool = True, days: int = 7) -> list[Email]:
        """Select a folder and return its newest messages (unread only, or everything from the last N days)."""
        typ, _ = self.conn.select(_quote(folder))
        if typ != "OK":
            print(f"  (folder {folder!r} not found, skipping)")
            return []
        if only_unread:
            criteria = ("UNSEEN",)
        else:
            since = time.strftime("%d-%b-%Y", time.gmtime(time.time() - days * 86400))
            criteria = ("SINCE", since)
        typ, data = self.conn.uid("SEARCH", None, *criteria)
        uids = data[0].split()[-limit:] if typ == "OK" and data[0] else []
        emails = []
        for uid in uids:
            # BODY.PEEK keeps the message unread until a rule says otherwise
            typ, msg_data = self.conn.uid("FETCH", uid, "(BODY.PEEK[])")
            if typ != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                continue
            msg = email.message_from_bytes(msg_data[0][1])
            name, addr = parseaddr(_decode(msg.get("From")))
            emails.append(Email(
                uid=uid.decode(),
                message_id=msg.get("Message-ID", "").strip(),
                sender=addr.lower(),
                sender_name=name,
                to=_decode(msg.get("To")),
                subject=_decode(msg.get("Subject")),
                date=msg.get("Date", ""),
                body=_body_of(msg),
                references=msg.get("References", ""),
                folder=folder,
            ))
        return emails

    # -- actions --------------------------------------------------------
    def mark_read(self, e: Email) -> None:
        self.conn.uid("STORE", e.uid, "+FLAGS", r"(\Seen)")

    def flag(self, e: Email) -> None:
        self.conn.uid("STORE", e.uid, "+FLAGS", r"(\Flagged)")

    def move(self, e: Email, folder: str) -> None:
        self.conn.create(_quote(folder))  # harmless if it already exists
        typ, _ = self.conn.uid("COPY", e.uid, _quote(folder))
        if typ == "OK":
            self.conn.uid("STORE", e.uid, "+FLAGS", r"(\Deleted)")
            self.conn.expunge()

    def save_draft(self, e: Email, body: str, from_name: str) -> None:
        msg = build_reply(e, body, self.address, from_name)
        self.conn.append(_quote(self.drafts_folder), r"(\Draft)", imaplib.Time2Internaldate(time.time()), msg.as_bytes())

    def send(self, e: Email, body: str, from_name: str) -> None:
        msg = build_reply(e, body, self.address, from_name)
        ctx = ssl.create_default_context()
        if self.smtp_port == 465:
            with smtplib.SMTP_SSL(self.smtp_host, self.smtp_port, context=ctx) as s:
                s.login(self.address, self.password)
                s.send_message(msg)
        else:
            with smtplib.SMTP(self.smtp_host, self.smtp_port) as s:
                s.starttls(context=ctx)
                s.login(self.address, self.password)
                s.send_message(msg)

    def send_many(self, messages: list[tuple[int, EmailMessage]]):
        """Send several messages over one SMTP connection. Yields (id, error or None) for each."""
        ctx = ssl.create_default_context()
        if self.smtp_port == 465:
            server = smtplib.SMTP_SSL(self.smtp_host, self.smtp_port, context=ctx)
        else:
            server = smtplib.SMTP(self.smtp_host, self.smtp_port)
            server.starttls(context=ctx)
        with server as s:
            s.login(self.address, self.password)
            for msg_id, msg in messages:
                try:
                    s.send_message(msg)
                    yield msg_id, None
                except smtplib.SMTPException as err:
                    yield msg_id, str(err)


def build_message(from_addr: str, from_name: str, to_addr: str, to_name: str, subject: str, body: str,
                  in_reply_to: str = "", refs: str = "") -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((from_name, from_addr))
    msg["To"] = formataddr((to_name, to_addr))
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid()
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = f"{refs} {in_reply_to}".strip()
    msg.set_content(body)
    return msg


class DemoMailbox:
    """Reads sample_emails.json and prints actions instead of touching a real inbox."""

    address = "demo@example.com"

    def __init__(self) -> None:
        self.items = json.loads((ROOT / "sample_emails.json").read_text(encoding="utf-8"))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def fetch(self, folder: str, limit: int, only_unread: bool = True, days: int = 7) -> list[Email]:
        emails = []
        for i, item in enumerate(self.items):
            item = dict(item)
            item_folder = item.pop("folder", "INBOX")
            if item_folder == folder:
                emails.append(Email(uid=f"demo-{i}", message_id=f"<demo-{i}@example.com>", folder=folder, **item))
        return emails[:limit]

    def mark_read(self, e): print(f"    [demo] mark read")
    def flag(self, e): print(f"    [demo] flag")
    def move(self, e, folder): print(f"    [demo] move to {folder}")
    def save_draft(self, e, body, from_name): print(f"    [demo] save draft to Drafts folder")
    def send(self, e, body, from_name): print(f"    [demo] SEND reply to {e.sender}")

    def send_many(self, messages):
        for msg_id, msg in messages:
            print(f"    [demo] SEND confirmation to {msg['To']}")
            yield msg_id, None


def open_mailbox(demo: bool):
    return DemoMailbox() if demo else ImapMailbox()
