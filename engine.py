"""The pipeline: fetch -> AI triage -> rules -> actions -> log."""
from __future__ import annotations

import re

import store
from ai import AIError, Assistant
from mailclient import build_message

EMAIL_RE = re.compile(r"^[a-z0-9._%+'-]+@[a-z0-9.-]+\.[a-z]{2,}$")


def confirmation_target(config: dict, triage: dict, e) -> tuple[str, str] | None:
    """Who gets the registration confirmation: (address, first name), or None if there's no safe address.

    The AI's answer is only trusted if the address really appears in the email, so a made-up
    address can never receive mail."""
    blocked = config.get("never_reply_to", [])
    addr = triage.get("registrant_email", "")
    if not (EMAIL_RE.match(addr) and (addr in e.body.lower() or addr == e.sender)):
        in_body = set(re.findall(r"[a-z0-9._%+'-]+@[a-z0-9.-]+\.[a-z]{2,}", e.body.lower()))
        if len(in_body) == 1:  # a form with exactly one address in it: that's the registrant
            addr = in_body.pop()
        else:
            addr = e.sender  # someone who registered by emailing us directly
    if not EMAIL_RE.match(addr) or any(b in addr for b in blocked):
        return None
    name = triage.get("registrant_name", "")
    if not name or name.split()[0].lower() not in (e.body + " " + e.sender_name).lower():
        name = e.sender_name if addr == e.sender else ""
    first = name.split()[0].strip(",.").capitalize() if name.strip() else "there"
    return addr, first

PRIORITY_ICON = {"high": "!!", "medium": " !", "low": "  "}


def rule_matches(rule: dict, triage: dict, e) -> bool:
    if not rule.get("enabled", True):
        return False
    when = rule.get("when", {})
    if "folder" in when and e.folder not in when["folder"]:
        return False
    if "category" in when and triage["category"] not in when["category"]:
        return False
    if "priority" in when and triage["priority"] not in when["priority"]:
        return False
    if "needs_reply" in when and triage["needs_reply"] != when["needs_reply"]:
        return False
    if "sender_contains" in when and not any(s.lower() in e.sender for s in when["sender_contains"]):
        return False
    if "subject_contains" in when and not any(s.lower() in e.subject.lower() for s in when["subject_contains"]):
        return False
    return True


def fast_match(config: dict, e) -> dict | None:
    """Known senders (e.g. Google Forms) are classified instantly by rule, with no AI call."""
    for rule in config.get("fast_rules", []):
        if any(s.lower() in e.sender for s in rule.get("sender_contains", [])):
            return rule
    return None


def fast_triage(rule: dict, e) -> dict:
    name = re.search(r"(?im)^\s*(?:full\s+)?name\s*[:\-]\s*(.+)$", e.body)
    addrs = set(re.findall(r"[a-z0-9._%+'-]+@[a-z0-9.-]+\.[a-z]{2,}", e.body.lower())) - {e.sender}
    return {
        "category": rule["category"], "priority": "low", "sentiment": "neutral",
        "summary": f"{rule['name']}: {e.subject}", "action_items": [],
        "needs_reply": False, "draft_reply": "",
        "registrant_name": name.group(1).strip() if name else "",
        "registrant_email": addrs.pop() if len(addrs) == 1 else "",
    }


def vip_group(config: dict, e) -> dict | None:
    """High-priority people: the first VIP group whose sender list matches this email."""
    for group in config.get("vip_groups", []):
        senders = [s.strip().lower() for s in group.get("senders", []) if s.strip() and not s.startswith("EXAMPLE")]
        if any(s in e.sender for s in senders):
            return group
    return None


def _clean_folder(name: str) -> str:
    return re.sub(r'[\\/"*?<>|]+', "-", name).strip() or "Other"


def event_folder(config: dict, e) -> str | None:
    """Registrations are split per event, e.g. Registrations/AI Builders Bootcamp, by keywords."""
    ev = config.get("event_folders", {})
    if not ev.get("enabled"):
        return None
    text = f"{e.subject}\n{e.body}".lower()
    for event in ev.get("events", []):
        if any(k.lower() in text for k in event.get("keywords", [])):
            return f"{ev.get('parent', 'Registrations')}/{_clean_folder(event['name'])}"
    return f"{ev.get('parent', 'Registrations')}/{_clean_folder(ev.get('other_folder', 'Other'))}"


def plan_actions(config: dict, triage: dict, e, vip: dict | None = None) -> list[str]:
    """Collect actions from every matching rule, de-duplicated, in a safe order."""
    actions: list[str] = []
    for rule in config["rules"]:
        if rule_matches(rule, triage, e):
            actions += [a for a in rule["actions"] if a not in actions]

    # branching: a registration goes into its event's own sub-folder
    if triage["category"] == "registration":
        sub = event_folder(config, e)
        if sub:
            actions = [f"move:{sub}" if a == "move:Registrations" else a for a in actions]

    # high-priority people: flag, and their own group folder wins over every other move
    if vip:
        actions = [a for a in actions if not a.startswith("move:")]
        actions = [f"vip:{vip['name']}"] + [a for a in actions if a != "flag"] + ["flag", f"move:{vip['folder']}"]

    blocked = any(p in e.sender for p in config.get("never_reply_to", []))
    if blocked or not triage["draft_reply"].strip():
        actions = [a for a in actions if a not in ("draft_reply", "auto_reply")]
    if "auto_reply" in actions:
        actions = [a for a in actions if a != "draft_reply"]  # sending supersedes drafting
        if not config.get("allow_auto_send"):
            actions = [("draft_reply" if a == "auto_reply" else a) for a in actions]

    # moving must come last: after a move the message UID is no longer valid in INBOX
    moves = [a for a in actions if a.startswith("move:")]
    return [a for a in actions if not a.startswith("move:")] + moves[:1]


DEFAULT_FOLDERS = [{"name": "INBOX", "only_unread": True}]


def process_inbox(mailbox, config: dict, mailbox_name: str) -> int:
    assistant = Assistant(config)
    total = 0
    for f in config.get("folders", DEFAULT_FOLDERS):
        emails = mailbox.fetch(f["name"], config.get("max_fetch_per_run", 1000),
                               only_unread=f.get("only_unread", True), days=f.get("days", 7))
        new = [e for e in emails if not store.already_processed(mailbox_name, e.key)]
        print(f"\n== {f['name']}: {len(emails)} checked, {len(new)} new")
        total += _process(mailbox, config, mailbox_name, assistant, new)
    send_confirmations(mailbox, config, mailbox_name)
    return total


def send_confirmations(mailbox, config: dict, mailbox_name: str) -> None:
    """Send queued registration confirmations, staying under the daily sending limit."""
    conf = config.get("registration_confirmation", {})
    queued = store.queued_confirmations(mailbox_name)
    if not queued:
        return
    room = max(0, conf.get("max_per_day", 500) - store.confirmations_sent_since(mailbox_name, 24))
    batch, waiting = queued[:room], len(queued) - room
    print(f"\n== Confirmations: {len(queued)} queued, sending {len(batch)}")
    if batch:
        sender_name = config.get("signature", config["owner_name"])
        messages = [(c["id"], build_message(mailbox.address, sender_name, c["to_addr"], c["to_name"] or "",
                                            c["subject"], c["body"], c["in_reply_to"] or "", c["refs"] or ""))
                    for c in batch]
        sent = 0
        try:
            for conf_id, error in mailbox.send_many(messages):
                if not error:
                    store.mark_confirmation(conf_id, "sent")
                    sent += 1
                elif _is_limit_or_temporary(error):
                    # Gmail's own daily limit (or a temporary hiccup): stop now, keep the rest queued
                    print(f"    Gmail paused sending ({error[:80]}). The rest stay queued and go out on a later run.")
                    break
                else:  # a permanent problem with this one address, e.g. it doesn't exist
                    store.mark_confirmation(conf_id, "failed", error)
                    print(f"    failed: {error[:120]}")
        except Exception as err:  # e.g. can't log in to SMTP: leave them queued for the next run
            print(f"    could not send confirmations right now ({err}); will retry next run")
        print(f"    sent {sent}")
    if waiting > 0:
        print(f"    {waiting} waiting: daily limit of {conf.get('max_per_day', 500)} reached, they'll go out later")


def _is_limit_or_temporary(error: str) -> bool:
    """Gmail reports its sending limit as 5.4.5 / 'limit exceeded'; 4xx codes and disconnects are temporary."""
    e = error.lower()
    return ("5.4.5" in e or "limit" in e or "quota" in e or "disconnect" in e
            or e.startswith("(4") or e.startswith("4"))


def _process(mailbox, config: dict, mailbox_name: str, assistant, new: list) -> int:
    ai_budget = config.get("max_emails_per_run", 50)  # the AI is slow: cap it, the rest wait for the next run
    processed = waiting = 0
    for e in new:
        rule = fast_match(config, e)
        if rule:
            triage = fast_triage(rule, e)
            print(f"\n> {e.sender_name or e.sender}: {e.subject[:70]}  [instant: {rule['name']}]")
        else:
            if ai_budget <= 0:
                waiting += 1
                continue
            ai_budget -= 1
            print(f"\n> {e.sender_name or e.sender}: {e.subject[:70]}")
            try:
                triage = assistant.triage(e)
            except AIError as err:
                print(f"    skipped: {err}")
                continue
        processed += 1

        vip = vip_group(config, e)
        if vip:
            triage["priority"] = "high"  # high-priority people always go to the top
        print(f"  {PRIORITY_ICON[triage['priority']]} {triage['category']} / {triage['priority']} - {triage['summary']}"
              + (f"  [VIP: {vip['name']}]" if vip else ""))
        actions = plan_actions(config, triage, e, vip)
        done: list[str] = []
        draft_status = None
        confirmation = None

        for action in actions:
            if action.startswith("vip:"):  # a label for the log and dashboard, nothing to do in Gmail
                done.append(action)
                continue
            try:
                if action == "confirm_registration":
                    conf = config.get("registration_confirmation", {})
                    target = confirmation_target(config, triage, e) if conf.get("enabled") else None
                    if not target:
                        if conf.get("enabled"):
                            print("    no confirmation: no valid registrant address found")
                        continue
                    if store.recently_confirmed(mailbox_name, target[0]):
                        print(f"    no confirmation: {target[0]} already got one today")
                        continue
                    confirmation = target
                elif action == "mark_read":
                    mailbox.mark_read(e)
                elif action == "flag":
                    mailbox.flag(e)
                elif action.startswith("move:"):
                    mailbox.move(e, action.split(":", 1)[1])
                elif action == "draft_reply":
                    mailbox.save_draft(e, triage["draft_reply"], config["owner_name"])
                    draft_status = "pending"
                elif action == "auto_reply":
                    mailbox.send(e, triage["draft_reply"], config["owner_name"])
                    mailbox.mark_read(e)
                    draft_status = "auto_sent"
                done.append(action)
            except Exception as err:  # one failed action shouldn't stop the others
                print(f"    action {action} failed: {err}")

        email_id = store.save_email(mailbox_name, e, triage, done)
        if draft_status:
            store.save_draft(email_id, triage["draft_reply"], draft_status)
        if confirmation:
            conf = config["registration_confirmation"]
            addr, first = confirmation
            body = conf["body"].replace("{first_name}", first)
            if addr == e.sender:  # they emailed us: answer in the same thread
                subject = e.subject if e.subject.lower().startswith("re:") else f"Re: {e.subject}"
                store.queue_confirmation(email_id, mailbox_name, addr, e.sender_name, subject, body,
                                         e.message_id, e.references)
            else:  # a form notification: write to the registrant directly
                store.queue_confirmation(email_id, mailbox_name, addr, "", conf["subject"], body)
            print(f"    confirmation queued for {addr} (Hi {first})")
        print(f"    actions: {', '.join(done) or 'none'}")

    if waiting:
        print(f"\n  {waiting} emails left for the next run (AI limit of {config.get('max_emails_per_run', 50)} per run)")
    return processed
