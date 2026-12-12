# MailPilot for Alina's Lab: setup guide

MailPilot watches the Alina's Lab inbox and does the following:
- files every **registration** into a folder for its event, e.g. `Registrations/AI Builders Bootcamp`,
- puts emails from **VIP people** (sponsors, partners, your team) into their own folders, `VIP/Sponsors`, `VIP/Partners`, `VIP/Team`, and stars them,
- **rescues registrations that Gmail wrongly put in Spam**,
- drafts friendly replies to real questions and partnership emails, which you approve before anything is sent,
- archives newsletters and leaves real scams in Spam.

It's **free**: the AI runs on your own computer, and no emails are sent to any AI company.

---

## Do these 3 things in Gmail and Tally first (10 minutes)

These fix the "registrations going to Spam" problem directly, even before MailPilot runs.

**1. Rescue the registrations already in Spam (do it today).**
Gmail permanently deletes Spam after 30 days.
- In the Gmail search bar, type: `in:spam from:tally.so`
- Tick the select-all checkbox (top left), then click **"Select all conversations that match this search"**.
- Click **Not spam**. All of them move to your inbox at once, and Gmail learns from it.

**2. Stop Tally emails from ever going to Spam again.**
- In the search bar, click the **filter icon** (right end of the bar).
- In **From**, type `tally.so`, then click **Create filter**.
- Tick **Never send it to Spam**. Also tick **Apply the label** → New label → `Registrations`.
- Click **Create filter**.

**3. Let Tally send each registrant their confirmation.**
Tally's own servers deliver these much more reliably than a Gmail account sending hundreds of emails.
- Open the form in Tally → **Integrations** (or **Settings** → **Email notifications**).
- Turn on **Respondent notifications**, the email that goes to the person who filled in the form. Write your thank-you text there, e.g. "You're registered! 🎉 We'll email you the details soon."
- Check that the email question in your form is linked to it, so Tally knows where to send it. If your Tally plan doesn't include respondent emails, MailPilot can send confirmations instead (see below).

**Tip:** Tally's **Submissions** tab (or a linked Google Sheet) is your real, complete registration list. The notification emails are just alerts.

---

## One-time setup with PowerShell (about 20 minutes)

**First, get your App Password** (in your browser):
- Go to https://myaccount.google.com/apppasswords. If Google asks, turn on 2-Step Verification first.
- Type `MailPilot` and click **Create**. Copy the **16 letters** shown in the pop-up.
- ⚠️ Copy the 16 letters, not the name. Never send them to anyone or paste them in a chat.

**Then open PowerShell** (Start → type `PowerShell` → Enter). For each step, paste the command, press **Enter**, and wait until it finishes.

**1. Install Python and Ollama**
```powershell
winget install Python.Python.3.12
```
```powershell
winget install Ollama.Ollama
```
Then **close PowerShell and open it again**.

**2. Download the AI** (about 2.5 GB)
```powershell
ollama pull qwen3:4b
```

**3. Unzip MailPilot to your Desktop** (if you haven't already)
```powershell
Expand-Archive "$HOME\Downloads\MailPilot-for-Alinas-Lab.zip" "$HOME\Desktop" -Force
```

**4. Go into the MailPilot folder**
```powershell
cd "$HOME\Desktop\MailPilot"
```

**5. Create your login file**
```powershell
Copy-Item .env.example .env
```

**6. Add your Gmail address** (type it when asked)
```powershell
$e = Read-Host "Type your Gmail address"; (Get-Content .env) -replace '^EMAIL_ADDRESS=.*', "EMAIL_ADDRESS=$e" | Set-Content .env; "Saved."
```

**7. Add your App Password** (paste the 16 letters when asked, then press Enter)
```powershell
$p = Read-Host "Paste your App Password here"; (Get-Content .env) -replace '^EMAIL_PASSWORD=.*', "EMAIL_PASSWORD=$p" | Set-Content .env; "Saved."
```
Keep `.env` private. It holds the key to your inbox, so never share it or upload it anywhere.

**8. Add your Alina's Lab info**
```powershell
notepad config.json
```
Fill in `known_facts`, `event_folders` and `vip_groups` (see the sections below), press **Ctrl + S**, and close Notepad.

**9. Try the demo**, then **run it on your real inbox**
```powershell
python main.py run --demo
```
```powershell
python main.py run
```
Open Gmail: new **Registrations** and **VIP** folders appear on the left.

---

## Everyday use

In PowerShell, go into the folder (step 4) and type `python main.py watch` (keep checking), `python main.py dashboard` (review and send replies) or `python main.py digest` (summary).

Or just double-click **`start.py`** and choose an option:

| Option | What it does |
|---|---|
| 1. Try the demo | Runs on 8 fake sample emails. Your inbox isn't touched. |
| 2. Check inbox once | Processes new mail and the last 7 days of Spam. Tally emails are filed instantly (about 1,000 per run); other emails go through the AI (up to 50 per run). |
| 3. Keep watching | Checks every 2 minutes until you close the window. |
| 4. Review drafts | Opens a page in your browser with all AI-drafted replies. Edit any, untick any you want to skip, then press **Send all replies** once. |
| 5. Daily summary | A short AI briefing of the last 24 hours. |

**AI-written replies are never sent until you press "Send all replies"** on the review page (it asks you to confirm first, and only sends the ticked ones).

**Registration confirmations are the one thing sent automatically.** This is a fixed thank-you message you write once in `config.json` under `registration_confirmation`; `{first_name}` is filled in for each person. It's limited to **500 a day**, which is about Gmail's own daily sending limit for a free account. If Gmail says the limit is reached, MailPilot pauses and the rest go out later, so nothing is lost. Note that your normal emails count toward the same Gmail limit, so on very busy days you may want to lower this number in `config.json` (`max_per_day`). Each person gets at most one a day, and an address is only used if it really appears in the email. If Tally already sends respondent confirmations (step 3 above), turn MailPilot's off to avoid sending two: set `"enabled": false`.

## Important: add your real facts first

Open `config.json` in Notepad and find `known_facts`. **The AI will only tell people things that are on this list.** If someone asks something that isn't on it, the reply says the team will get back to them about that question, and it's added to your to-do list.

Replace the `EXAMPLE` lines with real answers, one per line, for example:
```
"Membership is free.",
"Hackathons are open to anyone aged 16+.",
"Registration closes 2 days before each event.",
```
Lines starting with `EXAMPLE` are ignored. The more real facts you add, the more useful the drafts become.

You can also change `signature` (currently "The Alina's Lab Team").

Every draft gets a second **fact-check** pass that removes anything not on your list. Still, always read the drafts before you press Send all.

## VIP people and event folders

Both are set in `config.json` (open it in Notepad).

**VIP groups** (`vip_groups`): each group has a folder and a list of senders. A sender can be a full address (`sponsor@company.com`) or a whole domain (`@company.com`). Emails from them are starred, moved to that folder, and get a draft reply for you to approve. Lines starting with `EXAMPLE` are ignored, so replace them with real addresses. Add more groups by copying one.

**Event folders** (`event_folders`): each event has a name and some keywords. If a keyword appears in the registration email (usually the Tally form title), it goes to `Registrations/<event name>`. If none match, it goes to `Registrations/Other`. When a new event opens, add it here with a word from its form title. Set `"enabled": false` to put all registrations in one `Registrations` folder.

In Gmail these show as nested labels in the left sidebar: **Registrations → AI Builders Bootcamp**, **VIP → Sponsors**, and so on. Gmail creates them the first time MailPilot uses them.

## Tips

- **The Gmail filter (step 2 at the top) is the strongest fix** for Tally registrations in Spam. MailPilot is the safety net: people who register by emailing you directly, and anything the filter misses.
- **To change how replies sound, or what counts as a registration,** edit `owner_context` and `category_hints` in `config.json`. Open it in Notepad.
- **If it's slow**, that's the free AI running on your computer, which takes about 20–60 seconds per email. A computer with 16 GB of memory is recommended.
- **If you see "Can't reach Ollama",** open the Ollama app from the Start menu and try again.
