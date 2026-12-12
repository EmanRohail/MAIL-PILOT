"""MailPilot - Alina's Lab: simple menu. Double-click this file (or run: python start.py)."""
import os
import subprocess
import sys

os.chdir(os.path.dirname(os.path.abspath(__file__)))

if not os.path.exists(".env"):
    print("No .env file yet. See START_HERE.md, step 5. You can still try the demo.\n")

COMMANDS = {
    "1": ["run", "--demo"],
    "2": ["run"],
    "3": ["watch"],
    "4": ["dashboard"],
    "5": ["digest"],
}

while True:
    print("""
 ===== MailPilot - Alina's Lab =====
  1. Try the demo (sample emails, inbox untouched)
  2. Check inbox once
  3. Keep watching the inbox
  4. Review drafts (opens in browser)
  5. Daily summary
  6. Exit
""")
    choice = input("Choose 1-6: ").strip()
    if choice == "6":
        break
    if choice in COMMANDS:
        try:
            subprocess.call([sys.executable, "main.py"] + COMMANDS[choice])
        except KeyboardInterrupt:
            print("\nStopped.")
