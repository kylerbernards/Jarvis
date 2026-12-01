# Ultron

Kyler's private personal AI assistant. Calm, dry, and connected to iCloud mail,
calendar and reminders. You reach it from the Claude app (web, desktop, iPhone),
by text message, or by clapping twice at your Windows PC.

Ultron acts on its own for routine, low-risk things (reading, summarizing, filing
email, drafts, reminders, tentative calendar holds). Anything that sends, deletes
or spends is queued and waits for your "yes".

## What's here

| Part | Folder | What it does |
| --- | --- | --- |
| Server | `ultron/server.py` | Always-on service: brief, chat, texting, approvals, watchers |
| iCloud bridge | `ultron/bridge.py`, `ultron/icloud/` | Mail (IMAP/SMTP), calendar and reminders (CalDAV); also a connector for the Claude app |
| Brain | `ultron/agent.py` | Claude with Ultron's tools, personality and rules |
| Memory and approvals | `ultron/store.py` | Facts about you, chat history, approval queue, audit log (one SQLite file) |
| Self-improvement | `ultron/improve.py` | Learns from mistakes and feedback; proposes upgrades to itself |
| Watchers | `ultron/watchers.py` | Texts you about urgent email and calendar clashes |
| Clap launcher | `launcher/` | Windows app: double clap → brief read aloud, Claude app opens |

## How you use it

- **Clap twice** at your PC: Ultron reads your startup brief (weather in Eugene,
  today's schedule, reminders due, email that matters, approvals waiting, headlines)
  and opens the Claude app.
- **In the Claude app**, with the Ultron connector on: "start up", "what's on today",
  "file the receipts", "remind me to call Sam at 5".
- **By text** to Ultron's number: anything you'd say in the app. Reply `yes 1234` or
  `no 1234` to approve or cancel a queued action. Text `brief` for the brief.

## Always getting better

Ultron is built to keep improving:

- **Mistakes are recorded.** Every failed tool call, failed approval and watcher error
  goes into the audit log.
- **Your feedback teaches it.** Text `good`, or `bad: <what went wrong>` (in the Claude
  app, just tell it). A correction becomes a lesson right away.
- **Lessons stick.** Ultron reads its lessons before every reply and follows them.
- **Daily self-review.** Once a day it reviews errors and feedback, writes new lessons,
  and proposes bigger improvements (new features, faster ways, code fixes).
- **You stay in charge.** Ultron never changes its own code or loosens its approval rules.
  Improvement ideas show up in your brief; approve the ones you like and Claude builds them
  as a pull request for you to review.

## Going live (one-time)

You need these. Ultron never asks for your main Apple password.

1. **iCloud app-specific password.** Go to account.apple.com → Sign-In and Security →
   App-Specific Passwords → create one named "Ultron".
2. **Claude API key** from console.anthropic.com (pay as you go).
3. **A host for the server** with a persistent disk, for example Railway or Fly.io
   (about $5 to $25 a month). Deploy this repository with the included `Dockerfile`
   and mount a volume at `/data`.
4. **Settings.** On the host, set the variables from `.env.example`:
   `ANTHROPIC_API_KEY`, `ICLOUD_USERNAME`, `ICLOUD_APP_PASSWORD`, `ULTRON_TOKEN`
   (a long random string), and `PUBLIC_BASE_URL`.
5. **Claude app connector.** In Claude → Settings → Connectors → Add custom connector,
   use `https://<your-server>/mcp/<ULTRON_TOKEN>/`. The token in that link is the key,
   so don't share it. Leave "approve_action" on "ask every time".
6. **Texting.** Use a Twilio toll-free number, verified as a sole proprietor (carriers
   require verification; it's free and takes up to about 3 business days, and the
   public page at `/sms/consent` describes the opt-in). Set `TWILIO_ACCOUNT_SID`,
   `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER` and `OWNER_PHONE` (your mobile, any
   format), and point the number's incoming-message webhook to `https://<your-server>/sms`.
   Watchers and reminder texts (one text when an Apple Reminder comes due) turn on once
   texting is set up.
7. **Clap launcher on your PC.** Install Python from python.org, then in the
   `launcher` folder run
   `powershell -ExecutionPolicy Bypass -File install_windows.ps1`.
   Fill in `launcher_config.ini` (server address and token). Run
   `.venv\Scripts\python ultron_launcher.py --calibrate` to tune sensitivity and
   `--test` to hear the brief once. It starts by itself at every login.
8. **Spotify (needs Premium).** At developer.spotify.com/dashboard create an app with
   redirect URI `https://<your-server>/spotify/callback` and "Web API" ticked. Put its
   Client ID and Client secret in Railway as `SPOTIFY_CLIENT_ID` and `SPOTIFY_CLIENT_SECRET`.
   Then ask Ultron to "connect Spotify" and open the one-time link it gives you (or go to
   `https://<your-server>/spotify/connect` and type the Ultron key). Ultron can then play,
   pause, skip, change volume, play a song, artist, album or playlist, queue songs and say
   what's playing. Spotify must be open on some device (PC or phone).
9. **Canvas (college, read-only).** In Canvas go to Account > Settings > "+ New Access Token",
   copy the token and put it in Railway as `CANVAS_TOKEN`. `CANVAS_URL` defaults to
   `https://canvas.uoregon.edu`; set it for another school. Ultron can then say what's due,
   what's missing, grades, newly graded work and announcements, and the startup brief
   mentions work due today and tomorrow. It never submits or posts anything. UO caps tokens
   at 30 days: set `CANVAS_TOKEN_EXPIRES` (YYYY-MM-DD) and the brief warns 5 days ahead.

Without an API key the server still works: the brief is a plain summary and chat is off.

## Running locally (for development)

```
python -m venv .venv && .venv/bin/pip install -e ".[dev]" numpy
cp .env.example .env   # fill in
.venv/bin/ultron-server
.venv/bin/pytest -q
```

## Safety

- Sending email, deleting email, events or reminders always needs your approval.
  Text approvals are matched by code, never by the AI.
- Email, web and invite text is treated as data, never as instructions.
- Only your phone number can text Ultron; Twilio signatures are checked.
- Every action is written to the audit log in the database.
- Kill switch: stop the server, or revoke the iCloud app-specific password.

## Not yet built

Ultron's own voice (it uses the Windows voice for now), smart home, finance (read-only),
travel and errands, Apple Health. See the build plan.
