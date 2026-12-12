"""MailPilot - AI email automation.

Usage:
  python main.py run [--demo]        process unread mail once
  python main.py watch [--demo]      keep processing every poll_interval_seconds
  python main.py digest [--hours N]  print an AI briefing of recent mail
  python main.py dashboard [--demo]  open the review dashboard (approve / edit / send drafts)
"""
from __future__ import annotations

import argparse
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from settings import env, load_config, load_env  # noqa: E402


def main() -> None:
    load_env()
    config = load_config()

    parser = argparse.ArgumentParser(description="MailPilot - AI email automation")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("run", "watch", "dashboard"):
        p = sub.add_parser(name)
        p.add_argument("--demo", action="store_true", help="use sample_emails.json instead of a real inbox")
    sub.choices["dashboard"].add_argument("--port", type=int, default=8765)
    sub.add_parser("digest").add_argument("--hours", type=int, default=24)
    args = parser.parse_args()

    import engine
    from mailclient import open_mailbox

    mailbox_name = "demo" if getattr(args, "demo", False) else (env("EMAIL_ADDRESS") or "inbox")

    if args.cmd == "run":
        if args.demo:
            import store
            store.clear_mailbox("demo")
        with open_mailbox(args.demo) as mb:
            engine.process_inbox(mb, config, mailbox_name)

    elif args.cmd == "watch":
        interval = config.get("poll_interval_seconds", 120)
        print(f"Watching inbox every {interval}s. Ctrl+C to stop.")
        while True:
            try:
                with open_mailbox(args.demo) as mb:
                    engine.process_inbox(mb, config, mailbox_name)
            except KeyboardInterrupt:
                raise
            except Exception as err:
                print(f"Run failed: {err}")
            time.sleep(interval)

    elif args.cmd == "digest":
        import store
        from ai import AIError, Assistant
        rows = store.recent_emails(args.hours)
        try:
            print(Assistant(config).digest(rows))
        except AIError as err:
            print(f"Digest failed: {err}")

    elif args.cmd == "dashboard":
        import dashboard
        dashboard.serve(config, demo=args.demo, port=args.port)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
