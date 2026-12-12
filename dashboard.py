"""A small local web page to review triaged mail and approve, edit or discard AI drafts."""
from __future__ import annotations

import json
import os
import secrets
import webbrowser
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import store
from mailclient import Email, open_mailbox

CSS = """
:root{--bg:#f6f7f9;--card:#fff;--text:#1d2330;--muted:#6b7385;--line:#e3e6ec;--accent:#3b5bdb;
--high:#d6336c;--medium:#e8890c;--low:#2f9e44}
@media (prefers-color-scheme:dark){:root{--bg:#14171d;--card:#1d212a;--text:#e7e9ee;--muted:#98a0b3;--line:#2c313c;--accent:#7c95ff}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}
main{max-width:880px;margin:0 auto;padding:24px 16px}h1{font-size:22px;margin:0 0 4px}.sub{color:var(--muted);margin:0 0 20px}
.stats{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:20px}.stat{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 14px}
.stat b{display:block;font-size:20px}.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;margin-bottom:12px}
.top{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap}.from{color:var(--muted);font-size:13px}
.subj{font-weight:600;margin:2px 0 6px}.pill{display:inline-block;font-size:12px;padding:2px 8px;border-radius:99px;border:1px solid var(--line);margin-right:4px}
.p-high{color:var(--high);border-color:var(--high)}.p-medium{color:var(--medium);border-color:var(--medium)}.p-low{color:var(--low);border-color:var(--low)}
ul{margin:6px 0;padding-left:20px}textarea{width:100%;min-height:150px;font:inherit;padding:10px;border-radius:8px;border:1px solid var(--line);background:var(--bg);color:var(--text)}
.btns{display:flex;gap:8px;margin-top:8px}button{font:inherit;padding:7px 14px;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--text);cursor:pointer}
button.primary{background:var(--accent);border-color:var(--accent);color:#fff}details summary{cursor:pointer;color:var(--muted);font-size:13px}
pre{white-space:pre-wrap;font:13px/1.5 inherit;color:var(--muted)}.status{font-size:13px;color:var(--muted)}.flash{background:var(--card);border-left:4px solid var(--accent);padding:10px 14px;border-radius:8px;margin-bottom:16px}
.sendbar{position:sticky;top:0;z-index:5;background:var(--card);border:1px solid var(--accent);border-radius:12px;padding:12px 16px;margin-bottom:14px;
display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}.sendbar .btns{margin:0}
.badges{margin:0 0 6px}.pill.vip{color:#b8860b;border-color:#e0b400;font-weight:600}
.inc-label{display:flex;align-items:center;gap:6px;font-size:13px;color:var(--muted);margin:8px 0 6px;cursor:pointer}
"""


def render(config: dict, rows: list[dict], token: str, flash: str = "") -> str:
    pending = sum(1 for r in rows if r["draft_status"] == "pending")
    confirmed = sum(1 for r in rows if r.get("conf_status") == "sent")
    vips = sum(1 for r in rows if '"vip:' in (r["actions_taken"] or ""))
    high = sum(1 for r in rows if r["priority"] == "high")
    cards = []
    for r in rows:
        items = json.loads(r["action_items"] or "[]")
        actions = json.loads(r["actions_taken"] or "[]")
        vip = next((a[4:] for a in actions if a.startswith("vip:")), "")
        folder = next((a[5:] for a in actions if a.startswith("move:")), "")
        badges = (f'<span class="pill vip">⭐ VIP: {escape(vip)}</span>' if vip else "") + \
                 (f'<span class="pill">📁 {escape(folder)}</span>' if folder else "")
        actions = [a for a in actions if not a.startswith("vip:")]
        draft = ""
        if r["draft_id"] and r["draft_status"] == "pending":
            d = r["draft_id"]
            draft = f"""
              <label class="inc-label"><input type="checkbox" class="inc" name="include_{d}" checked onchange="updateCount()">
                Include in "Send all"</label>
              <textarea name="body_{d}">{escape(r['draft_body'])}</textarea>
              <div class="btns"><button name="discard" value="{d}">Discard this draft</button></div>"""
        elif r["draft_id"]:
            draft = f'<p class="status">Reply {escape(r["draft_status"].replace("_", " "))}.</p>'
        if r.get("conf_to"):
            label = {"sent": "✓ Confirmation sent to", "queued": "Confirmation waiting to send to",
                     "failed": "⚠ Confirmation failed for"}.get(r["conf_status"], "Confirmation:")
            draft += f'<p class="status">{label} {escape(r["conf_to"])}</p>'
        cards.append(f"""
        <div class="card">
          <div class="top">
            <div><div class="from">{escape(r['sender_name'] or '')} &lt;{escape(r['sender'])}&gt;</div>
                 <div class="subj">{escape(r['subject'] or '(no subject)')}</div></div>
            <div><span class="pill p-{r['priority']}">{r['priority']}</span><span class="pill">{escape(r['category'])}</span></div>
          </div>
          {f'<div class="badges">{badges}</div>' if badges else ''}
          <div>{escape(r['summary'])}</div>
          {'<ul>' + ''.join(f'<li>{escape(i)}</li>' for i in items) + '</ul>' if items else ''}
          <p class="status">Done: {escape(', '.join(actions) or 'nothing')}</p>
          {draft}
          <details><summary>Original email</summary><pre>{escape(r['body'] or '')}</pre></details>
        </div>""")

    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>MailPilot</title><style>{CSS}</style></head>
<body><main><h1>MailPilot</h1><p class="sub">Last 48 hours, sorted by AI for {escape(config['owner_name'])}</p>
{f'<div class="flash">{escape(flash)}</div>' if flash else ''}
<div class="stats"><div class="stat"><b>{len(rows)}</b>processed</div><div class="stat"><b>{high}</b>high priority</div>
<div class="stat"><b>{vips}</b>⭐ VIP emails</div>
<div class="stat"><b>{confirmed}</b>registrations confirmed</div>
<div class="stat"><b>{pending}</b>drafts to review</div></div>
<form method="post" action="/drafts">
<input type="hidden" name="token" value="{token}">
{f'''<div class="sendbar">
  <span>Read the drafts below. Edit any you like, untick any you don't want to send, then send them together.</span>
  <div class="btns">
    <button class="primary" name="op" value="send_all" onclick="return confirmSend()">Send all replies (<span id="n">{pending}</span>)</button>
    <button name="op" value="save">Save edits</button>
  </div>
</div>''' if pending else ''}
{''.join(cards) or '<p class="sub">Nothing processed yet. Run <code>python main.py run</code>.</p>'}
</form>
<script>
function updateCount() {{
  var el = document.getElementById('n');
  if (el) el.textContent = document.querySelectorAll('.inc:checked').length;
}}
function confirmSend() {{
  var n = document.querySelectorAll('.inc:checked').length;
  if (!n) {{ alert('No replies are ticked.'); return false; }}
  return confirm('Send ' + n + ' repl' + (n === 1 ? 'y' : 'ies') + ' now?');
}}
</script>
</main></body></html>"""


def serve(config: dict, demo: bool, port: int) -> None:
    token = secrets.token_urlsafe(16)  # stops other websites from posting to this local page

    class Handler(BaseHTTPRequestHandler):
        flash = ""

        def log_message(self, *a):
            pass

        def _html(self, body: str, code: int = 200):
            data = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path != "/":
                return self._html("Not found", 404)
            self._html(render(config, store.recent_emails(48), token, Handler.flash))
            Handler.flash = ""

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            form = {k: v[0] for k, v in parse_qs(self.rfile.read(length).decode("utf-8")).items()}
            if form.get("token") != token or self.path != "/drafts":
                return self._html("Forbidden", 403)

            # every pending draft on the page: keep its (possibly edited) text whatever button was pressed
            drafts = {}
            for key, value in form.items():
                if key.startswith("body_") and key[5:].isdigit():
                    d = store.get_draft(int(key[5:]))
                    if d and d["status"] == "pending":
                        d["body"] = value.replace("\r\n", "\n")
                        store.update_draft(d["id"], body=d["body"])
                        drafts[d["id"]] = d

            if form.get("discard", "").isdigit():
                d = drafts.get(int(form["discard"]))
                if d:
                    store.update_draft(d["id"], status="discarded")
                    Handler.flash = f"Draft to {d['sender']} discarded."
            elif form.get("op") == "save":
                Handler.flash = "Edits saved."
            elif form.get("op") == "send_all":
                chosen = [d for i, d in drafts.items() if f"include_{i}" in form]
                if not chosen:
                    Handler.flash = "No replies were ticked, so nothing was sent."
                else:
                    sent, failed = [], []
                    try:
                        with open_mailbox(demo) as mb:
                            for d in chosen:
                                original = Email(uid=d["uid"], message_id=d["message_id"], sender=d["sender"],
                                                 sender_name=d["sender_name"], to="", subject=d["subject"],
                                                 date="", body="", references=d["refs"] or "")
                                try:
                                    mb.send(original, d["body"], config.get("signature", config["owner_name"]))
                                    store.update_draft(d["id"], status="sent")
                                    sent.append(d["sender"])
                                except Exception as err:
                                    failed.append(f"{d['sender']} ({err})")
                    except Exception as err:
                        failed.append(f"could not connect to the mailbox ({err})")
                    Handler.flash = f"Sent {len(sent)} repl{'y' if len(sent) == 1 else 'ies'}."
                    if failed:
                        Handler.flash += " Failed: " + "; ".join(failed)
            self.send_response(303)
            self.send_header("Location", "/")
            self.end_headers()

    url = f"http://127.0.0.1:{port}/"
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Dashboard running at {url}  (Ctrl+C to stop)")
    if not os.environ.get("MAILPILOT_NO_BROWSER"):
        try:
            webbrowser.open(url)
        except Exception:
            pass
    server.serve_forever()
