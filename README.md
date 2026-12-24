# Me & You

![Python](https://img.shields.io/badge/Python-3.10%2B-blue)
![Django](https://img.shields.io/badge/Django-5.2-green)
![License](https://img.shields.io/badge/License-All%20rights%20reserved-lightgrey)

## Project Overview

Me & You is a playful, mobile-friendly web application built with Django for two people to share a private, interactive game experience. Each person has an account; partners share a private couple space (and friends can share friends spaces), choose from several themed game modes, and play through the same shuffled deck of questions, challenges, and prompts together.

The app is designed to feel like a lightweight social game that can be played casually at home, during dates, or in any private setting. It also includes support for custom questions so each couple can personalize the experience.

visit https://me-nd-you.onrender.com

## Key Features

- Email accounts with display names; partners never see each other's email
- Email verification (a reminder, never a requirement) and password reset by email
- Private spaces, joined with a single-use invitation link: one couple space and up to five friends spaces each (friends get only questions chosen for friends, at Sweet); the same two people share only one space. Every page, API and socket names its space, and anyone not in it gets the same "Not found"
- Multiple game modes including Questions, Truth or Dare, Challenges, Spicy Only, Mixed Mode, and Would You Rather (3,105 questions)
- One shared mode per couple, shown on every member page ("Now playing"); switching is a request the partner accepts, and every mode keeps its progress
- Truth or Dare and Challenges in turns (unlimited skips): a truth is answered by typing (sent once, seen straight away, with reactions) or "Said it out loud"; a dare or challenge is marked Done and the partner says "Yes, they did it" or "Not yet"
- Mixed Mode plays each card its own mode's way (questions and Would You Rather together, truths, dares and challenges in turns), worked out from stored data
- Would You Rather: each partner picks privately, and both picks are revealed together
- A Settings page (game, notifications, account, privacy and data, danger zone); the space page keeps the essentials
- Press feedback on every button and card, and a short vibration on Android phones (switchable per device)
- A comfort level, Sweet or Spicy, that each partner sets on the space page; the couple plays at the lower of the two ("Playing at: Sweet"), enforced on the server in every mode. Spicy Only needs Spicy, and lowering the level mid-game replaces a Spicy card at once
- Adding your own prompt matches the mode: a Truth/Dare choice in Truth or Dare, and a category in Mixed Mode
- A server-held game: both partners always see the same card, in real time over WebSockets
- Questions mode: each partner can answer privately, and both answers are revealed together once you've both answered (answering is optional)
- Flip-card prompts, and custom questions that join the shared deck straight away
- Leaving a couple closes it for both partners, and both get a neutral email and notice; an admin can restore it within 30 days, after which it is permanently deleted
- A short beta privacy notice (`/privacy/`); an 18+ confirmation and separate explicit consents at sign-up, asked again when the notice's version changes
- "Download my data" (JSON) and account deletion with a 7-day undo, from the profile page
- No third parties in the page: the Outfit font is served by the app itself
- Private couple chat from a floating icon on the play page, space page and mode menu: unread badge, partner presence ("Playing Truth or Dare", "Last seen 5 min ago"), typing indicator, and deleting your own messages, and replying to a message (swipe right on phones, "Reply" on computers)
- Emoji reactions on chat messages and revealed answers, with a quick row and "+" for any emoji
- End-to-end encrypted chat: only the two people's phones can open the messages (see Known Limitations)
- Mobile-friendly, installable PWA; offline it opens to an offline page, and nothing personal is stored on the device

## Screenshots

> Placeholder screenshots for future documentation.


![Game Modes](static/screenshots/modes.png)

![Play Screen](static/screenshots/play.png)

## Tech Stack

- Python
- Django
- Django REST Framework
- Django Channels
- SQLite (default development database)
- HTML, CSS, and JavaScript
- Progressive Web App (PWA) support

## Installation and Local Setup

### Prerequisites

- Python 3.10 or higher
- pip
- Virtual environment tool (optional but recommended)

### Setup Instructions

1. Clone the repository:
   ```bash
   git clone https://github.com/Eniola-as/me_nd_you.git
   cd me_nd_you
   ```

2. Create and activate a virtual environment:
   ```powershell
   # PowerShell (Windows)
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
   ```bash
   # Bash (macOS/Linux; in Git Bash on Windows, use .venv/Scripts/activate)
   python -m venv .venv
   source .venv/bin/activate
   ```

3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

4. Create your local settings file from the template. The app will not start
   without it, because `SECRET_KEY` has no default:
   ```powershell
   Copy-Item .env.example .env   # PowerShell
   ```
   ```bash
   cp .env.example .env          # Bash
   ```
   Then replace `SECRET_KEY` in `.env` with a long random string, and set
   `CHAT_ENCRYPTION_KEYS` to a key of your own so chat works locally
   (`.env.example` shows the one-line command that makes one). Never reuse
   the production key locally.

5. Apply database migrations (this also loads the question bank):
   ```bash
   python manage.py migrate
   ```
   Run this again after pulling new code. If `runserver` says "You have
   unapplied migrations", the app's pages will fail until you do.

6. Start the development server (Daphne's ASGI server, so WebSockets work
   locally too):
   ```bash
   python manage.py runserver
   ```

Deployment to Render is described in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Running the Tests

```bash
python manage.py test accounts couples game play chat notifications insights
node --test "tests/js/*.test.js"
```

The JavaScript tests need Node.js 20 or newer and have no dependencies to install.

### Known flaky tests

- `couples.test_space_isolation.SocketTests.test_presence_is_per_space` (and the
  other live-socket tests that open a `WebsocketCommunicator`): on a heavily
  loaded machine, `connect()` can time out (`asyncio.CancelledError` in
  `receive_output`, then `assert (await ann.connect())[0]` fails). Seen once on
  2 Dec 2026, right after a restart, when the first half of the suite took 59
  minutes instead of about 4. The file passed on its own straight after, and a
  full re-run of that half passed in 203 seconds on the same code. If it fails
  again on a normal-speed run, treat it as a real failure.

## Running the Development Server

After setup, open your browser and visit:

```text
http://127.0.0.1:8000/
```

Create an account, start a couple space, send your partner the invitation link, then choose a game mode and play.

## Project Structure

```text
me_nd_you/
├── accounts/        # Email accounts, sign-in, display names
├── couples/         # Couple spaces, invitations, leaving and admin recovery
├── game/            # Question bank, landing/modes/play pages, custom questions
│   ├── fixtures/
│   │   └── questions.json
│   ├── templates/
│   │   └── game/
│   ├── migrations/
│   ├── tests/
│   ├── models.py
│   ├── views.py
│   └── urls.py
├── play/            # Server-authoritative game engine: rooms, actions, WebSockets
├── chat/            # Couple chat: encrypted messages, reactions, presence, WebSocket
├── me_nd_you/
│   ├── settings.py
│   ├── urls.py
│   └── asgi.py
├── static/
│   ├── icons/
│   ├── js/
│   └── service-worker.js
├── tests/
│   └── js/
├── manage.py
├── requirements.txt
└── .env.example
```

## How the Game Works

1. Each person creates an account; one starts a couple space (or a friends space) and sends the other a single-use invitation link.
2. Either partner picks a game mode.
3. The server shuffles that mode's questions (plus the couple's own) into one deck for the couple.
4. Next and Reset are requests to the server, which applies each one once, in order, and sends both partners the same card.
5. Players flip the card, move on, and add their own questions, which join the deck for both.

## Pre-launch Checklist

Built:

- An 18+ age confirmation at sign-up (no birth date)
- A beta privacy notice (`/privacy/`, linked from every page), with explicit, separate consents at sign-up (18+; the beta notice; intimate content; data stored outside Nigeria), each stored with its time and version; existing accounts accept before continuing. The full privacy policy and the Terms of Use are deferred and unpublished until their legal review
- Self-hosted fonts, so no third party sees visitors
- "Download my data" from the profile page (password, 3 an hour), including viewer-specific game progress and a closed space's data while retained
- Account deletion by users, with a 7-day undo (signing in cancels); email confirmation is available only when an email provider is configured
- Closed couple spaces become eligible for deletion 30 days after closing, with in-app notices; email notices are available only when a provider is configured
- Purging without a worker: at most hourly when the app receives a request, plus a daily GitHub Actions trigger once `PURGE_TOKEN` is set up (docs/DEPLOYMENT.md, "Daily purge trigger"). `python manage.py purge_deleted_accounts` can also be run manually
- The admin pages never show custom-question text

Still to do by the owner before launch:

- Set `DATABASE_URL` in the Render dashboard to the Oregon database's internal connection string; keep it private
- Email goes out through the owner's Gmail once the script is set up (docs/DEPLOYMENT.md, "Email through Gmail"). Without a provider, verification and password recovery are off; the app fails closed instead of writing email contents to logs
- The polished Terms of Use and the full legal review (deferred for the beta)
- Set `PRIVACY_CONTACT_EMAIL` in the Render dashboard (`accounts.E004` until it is)
- A short data-breach response plan: affected users told at once for high-risk breaches, and the Nigeria Data Protection Commission (NDPC) notified within 72 hours (described in the privacy policy, section 11)

## Roadmap

In this order, each with its own plan and approval first:

1. Comfort setting (Sweet / Spicy), chosen by each partner, the couple playing at the lower of the two, enforced on the server in every mode (built, not deployed yet)
2. Would You Rather with private picks, revealed together (done for the beta)
3. Saved answer history for Questions mode, encrypted at rest like chat, and included in data export and account deletion (built: both partners opt in; see docs/PRODUCT_DECISIONS.md §10)
4. PWA offline loading and install (done for the beta)
5. Deploy to Render
6. Then the Product Expansion Master Plan ([docs/EXPANSION_PLAN.md](docs/EXPANSION_PLAN.md)): new games, Couples and Friends spaces, personalisation

## Future Improvements

- An app lock (PIN)
- Disappearing messages
- Improve multiplayer syncing for more reliable real-time play
- Add admin tools for managing prompts and categories
- Improve the UI with richer animations and accessibility enhancements
- Add more moderation controls for custom questions
- Support deployment improvements for a more stable live experience

## Known Limitations

> ## Live Beta Notice

The live version is a small beta on Render's free hosting tier. The app supports real-time multiplayer while its single server process is running.

The live database is Render's Free PostgreSQL: it has no backups, expires 30 days after it was created and is deleted after a 14-day grace period, taking every account, space and saved answer with it. It is a demo database; move to a paid database with backups before real users or any promotion (see docs/DEPLOYMENT.md). The service can sleep, restart or redeploy; those events disconnect live sessions, which reconnect when possible. The first request after sleep may be slow.

Live updates between partners use Channels' in-memory layer, which works within one server process. Running several processes would need a shared layer such as Redis.

Changing an account's email address isn't possible yet.

Accounts whose 7-day cancellation window has ended and couple spaces closed more than 30 days ago are eligible for permanent deletion. Cleanup runs at most once an hour per server process on an app request; the Render build does not run cleanup. If the beta is idle, cleanup can happen later than those eligibility periods; once the daily purge trigger is set up, it also runs once a day (GitHub can start that run late). Email notices need an email provider.

Email verification, password reset and account/closure email notices work once an email provider is configured. Until then, people who forget their password can't recover their account. Local development uses the console email backend.

Signing up with an email that already has an account shows a generic message. Because sign-up signs new users in straight away, the page still differs from a successful sign-up, so checking whether an email is registered is slowed (5 attempts per minute per client), not prevented.

Chat messages are end-to-end encrypted (`chat/keys.py`, `static/js/chat-keys.js`) once both people have opened a version with it: phones hold the keys, and the server stores only locked messages and locked keys. It doesn't hide who wrote when, replies, read receipts or emoji reactions; it has no per-message forward secrecy; there's no code to compare, so a new phone is only announced in the chat; the password backup is as strong as the password; and people still trust the server to send them honest code. Messages from before that, saved answers, Daily answers and Moments are encrypted at rest with the key in `CHAT_ENCRYPTION_KEYS`, which the server holds. **Losing every key in `CHAT_ENCRYPTION_KEYS` permanently loses those**; there is no recovery (see docs/DEPLOYMENT.md).

Chat presence ("online", "Playing …") is tracked in the server's memory, in the one Daphne process, like the channel layer. If a phone loses its connection without closing it (for example out of signal), the partner may keep seeing "online" until the server notices the connection has dropped. Closing or leaving the page updates it at once. "Last seen" is stored.

On phones, pages with the chat icon scroll inside the area above the icon, so the browser's address bar may not hide while you scroll.

The app installs as a PWA. Offline, it opens to an offline page: playing and chatting need a connection. The service worker (served from `/service-worker.js`) caches only public static files and the offline page, never a signed-in page, the API or account traffic.

Would You Rather buttons show the two options when the question splits cleanly into "A or B"; otherwise they read "Option A" / "Option B" next to the full question.

Emoji show in each device's own style (Apple, Samsung, Google, Microsoft): no font in the app overrides them. Only in Emoji Decoder, a device that can't draw a flag (Windows shows 🇳🇬 as "NG") gets Google's Noto images instead (static/emoji/noto/); Apple devices never do. Elsewhere in the app, Windows still shows flags as two letters.

## License

All rights reserved. You may read this code, but not copy, change, share or run it without permission. See [LICENSE](LICENSE).

## Author

- GitHub: [Eniola-as](https://github.com/eniola-as)
