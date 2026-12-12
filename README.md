# MailPilot: AI email automation

MailPilot reads your inbox and uses AI to sort each new email. By default it runs a free local model through [Ollama](https://ollama.com), so no API key is needed and nothing leaves your computer. To use Claude instead, set `"provider": "claude"` in `config.json`.

It's set up for **Alina's Lab**: registrations are filed into a `Registrations/<event>` folder, and emails from VIP senders go to their own `VIP/<group>` folder. It also checks the **spam folder** from the last 7 days and moves real registrations and real mail out of it, so sign-ups aren't missed.

Setup for the free local model (one time):

```bash
ollama pull qwen3:4b
```

The Ollama app needs to be running whenever you use MailPilot.

For every message it:

1. **Triages** it: category, priority, sentiment, a one-line summary and action items.
2. **Applies your rules** (in `config.json`): flag, mark read, move to a folder, draft a reply, or auto-reply.
3. **Drafts replies** in your voice and saves them to your mailbox's Drafts folder and to the review dashboard.
4. **Logs** everything to `mailpilot.db`, which feeds a daily AI digest.

By default **nothing is ever sent automatically**. Replies wait as drafts until you approve them.

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env     # then fill in your API key and mailbox details
```

For Gmail you need an **App Password**, not your normal password. Turn on 2-Step Verification, then create one at https://myaccount.google.com/apppasswords.

## Use

```bash
python main.py run --demo       # try it on 6 sample emails (needs only the API key)
python main.py run              # process your real unread mail once
python main.py watch            # keep running, checking every poll_interval_seconds
python main.py dashboard        # review / edit / send drafts at http://127.0.0.1:8765
python main.py digest           # AI briefing of the last 24 hours
```

## Customise (`config.json`)

- `owner_name`, `owner_context`: who you are and how replies should sound.
- `categories`: the labels Claude can choose from.
- `folders`: which folders to check. The spam folder is named `[Gmail]/Spam` on Gmail, `Junk Email` on Outlook and `Junk` on most others.
- `category_hints`: tell the AI what each category means. This is the best way to improve sorting.
- `rules`: `when` matches on `folder`, `category`, `priority`, `needs_reply`, `sender_contains`, `subject_contains`.
  The available actions are `flag`, `mark_read`, `move:<Folder>`, `draft_reply` and `auto_reply`.
- `allow_auto_send`: must be `true` before any `auto_reply` rule actually sends. Otherwise those replies are saved as drafts.
- `vip_groups`: each group has a `folder` (e.g. `VIP/Sponsors`) and `senders` (addresses or `@domains`). VIP emails are flagged, get a draft reply and are moved to that folder instead of anywhere else.
- `event_folders`: registrations moved to `Registrations` go to `Registrations/<event>` when one of the event's `keywords` is in the email, otherwise `Registrations/<other_folder>`. Set `enabled` to `false` for a single folder.
- `never_reply_to`: senders that never get a draft or a reply, such as noreply addresses.
- `model` / `effort`: the defaults are `claude-opus-5-5` at `low` effort, which is fast and cheap for triage.

## Safety

- Email content is passed to Claude as untrusted data. Phishing-style instructions inside an email count as a spam signal and are never followed.
- Mail is read with `BODY.PEEK`, so it stays unread unless a rule marks it read.
- The dashboard only listens on 127.0.0.1, and every form carries a per-session token.
