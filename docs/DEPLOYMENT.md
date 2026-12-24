# Deploying Me & You on Render

This is the runbook for the PostgreSQL + Daphne setup in `render.yaml`.
Render uses a manually created web service, so dashboard commands—not
`render.yaml`—control its active build and start commands.

## Architecture at launch

- **One web instance running one Daphne process.** Daphne serves both HTTP and
  WebSockets (`me_nd_you.asgi:application`). On Render's free web plan, the
  service sleeps after 15 minutes without inbound traffic; its next request
  can take about a minute, and sleeping/restarts can drop WebSocket sessions.
- **Managed PostgreSQL**, reached through `DATABASE_URL`. Without it the app
  falls back to a local SQLite file, which is for development only; the
  deploy check `game.W002` warns about that.
- **No Redis.** The channel layer and cache are in memory, inside the single
  Daphne process.

### Free-plan deploy commands

Render's Free web service does not provide a pre-deploy command. Run database
migrations in the build command instead. This means the current database is
changed during the build while the previous app version may still be serving;
take a database backup before deploying whenever the data must be retained.
The Free PostgreSQL database has no backups and expires after 30 days, so do
not treat beta data as durable. Account and couple retention cleanup runs at
most hourly on app requests, and once a day from GitHub Actions when the
daily purge trigger is set up (below).

## Current Hobby workspace limits

The Render dashboard currently identifies Hobby as the workspace's $0/month
plan, **plus compute costs for paid service plans**. It lists 5 GB of
bandwidth ($0.15/GB after), 500 build minutes, two custom domains
($0.25/domain after), unlimited projects with two environments, and up to 25
services. Monitor bandwidth and do not select a paid compute size unless
intended. The workspace currently shows 14-day log retention and retention of
15 builds. These limits can change; confirm them in the dashboard before
relying on them.

### What the single process means

Everything below holds only while there is exactly one Daphne process:

| Works with one process | Needs Redis (shared channel layer / cache) |
|---|---|
| WebSocket rooms (all sockets live in the one process) | More than one process or instance |
| Rate limits (counts kept in process memory) | Rate limits that hold across instances |
| Question cache | Presence and chat across instances |
| | Rooms surviving overlapping deploys |

During a deploy, sockets on the old process drop and pages reconnect to the
new one (the client retries with backoff). Rate-limit counts and cached
question lists reset on every restart.

## Environment variables

| Variable | Value | Where |
|---|---|---|
| `SECRET_KEY` | A new long random value. **The old key is in git history: rotate it.** | Dashboard only |
| `DEBUG` | `False` | `render.yaml` |
| `ALLOWED_HOSTS` | `me-nd-you.onrender.com` (plus any custom domain) | `render.yaml` |
| `PYTHON_VERSION` | `3.13.7` | `render.yaml` |
| `DATABASE_URL` | The database's **internal** connection string | Dashboard |
| `DATABASE_POOL` | Optional: how many database connections are kept open and shared (default 8; 0 turns the pool off). PostgreSQL only. | Dashboard |
| `TRUSTED_PROXY_COUNT` | Number of proxies in front of the app. **Verify with Render; don't guess.** Until set, all visitors share one rate-limit bucket (`game.W001`). On Render, sign-in, sign-up and invitation limits tell visitors apart by Cloudflare's `CF-Connecting-IP` instead (`accounts/limits.py`), so they don't wait for it. | Dashboard |
| `ADMIN_URL` | A hard-to-guess path ending in `/` | Dashboard |
| `EMAIL_PROVIDER` | Optional: `gmail` (the owner's own, see "Email through Gmail"), `brevo`, `resend` or `postmark`. Mail goes through the provider's HTTPS API; there is no SMTP option. Without a provider, outbound email is safely disabled (`accounts.W001`); no email contents are written to logs. | Dashboard |
| `EMAIL_API_KEY` | The provider's API key (Postmark: the server token) (`accounts.W002` if a provider is selected). | Dashboard |
| `EMAIL_SCRIPT_URL` | With `gmail` only: the Apps Script web app's address, ending in `/exec` (`accounts.W007`). | Dashboard |
| `DEFAULT_FROM_EMAIL` | The sending address, e.g. `hello@your-domain`; it must be verified with the provider (`accounts.W003` if a provider is selected). | Dashboard |
| `CHAT_ENCRYPTION_KEYS` | One or more Fernet keys, comma-separated; the first encrypts new messages, all can decrypt. **Required:** the app refuses to start in production without it. **Losing it loses every chat message** (see "Chat encryption key" below). | Dashboard only |
| `PRIVACY_CONTACT_EMAIL` | The owner's privacy contact. The address that answers privacy requests; shown on `/privacy/`, `/terms/` and in account emails (`accounts.W004`). | Dashboard |
| `VAPID_PUBLIC_KEY` | Optional: turns on push notifications (alerts when the app is closed). Generate the pair once with `python manage.py generate_vapid_keys`. Without both keys push is off and in-app notifications still work. | Dashboard |
| `VAPID_PRIVATE_KEY` | The private half of that pair. **Keep it secret and stable:** a new pair unsubscribes every device. | Dashboard only |
| `VAPID_SUBJECT` | Optional; defaults to `mailto:` + `PRIVACY_CONTACT_EMAIL`. A contact push services may use about problems. | Dashboard |
| `PURGE_TOKEN` | Optional: turns on the daily purge trigger. A random value of at least 32 characters, the same as the GitHub repository secret of the same name (see "Daily purge trigger"). Unset or shorter, the trigger is off (`accounts.W005`/`W006`). | Dashboard only |
| `SECURE_HSTS_SECONDS` | Optional; default 3600. Raise once HTTPS is confirmed; production uses `31536000` (one year) since 2026-12-15. | Dashboard |
| `CONTENT_SECURITY_POLICY_ENFORCE` | Optional; default off. Off, the Content-Security-Policy is sent as `Content-Security-Policy-Report-Only` (violations only show in the browser console). Set to `True` once a deploy shows no violations in the console. | Dashboard |
| `RENDER_EXTERNAL_HOSTNAME` | Set by Render automatically | — |

`render.yaml` lists the dashboard-only variables with `sync: false`, so their
values never enter the repository.

## Deployment checklist

1. **Rotate `SECRET_KEY`** in the dashboard.
2. **Keep the dashboard commands aligned with `render.yaml`.** The manually
   created service uses `pip install -r requirements.txt && python manage.py
   collectstatic --noinput && python manage.py migrate --noinput` as its build
   command and `daphne -b 0.0.0.0 -p $PORT me_nd_you.asgi:application` as its
   start command. Do not configure a pre-deploy command on the Free plan.
3. **Confirm the plan and region before relying on resources.** The current
   web service uses Render's Free instance; the PostgreSQL database was
   created on the Free plan in Oregon. It is limited to 1 GB, expires 30 days
   after creation, has a 14-day upgrade grace period, and has no backups;
   after the grace period it is deleted. Do not treat it as durable storage.
   Use a paid database with backups if beta data must be retained.
4. **Find out the proxy count** for `TRUSTED_PROXY_COUNT`.
5. **Email goes out through the owner's Gmail** (owner, 2026-12-24: password
   reset; Brevo closed the account for sending the same day). See "Email
   through Gmail" below. Turn it on together with the deploy whose
   `POLICY_VERSION` names Google: people agree to it before any email goes
   out. Unset `EMAIL_PROVIDER` to turn email off again: the pages then say
   that reset is unavailable, and nothing is printed or logged.
6. **Create the chat encryption key** on your own computer, put it in
   `CHAT_ENCRYPTION_KEYS` in the dashboard, and **store a copy outside
   Render** (a password manager) before the first chat message exists:
   ```bash
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```
7. **Review `/privacy/` before deployment.** The notice distinguishes
   confirmed facts from unverified ones; do not replace unknowns with guesses.
   Update it if provider facts change. `check --deploy` refuses while `[CHECK]` or
   `[DEPENDS ON]` placeholders remain (`accounts.E002`/`E003`), while
   `POLICY_VERSION` contains "draft" (`accounts.E001`), or while
   `PRIVACY_CONTACT_EMAIL` is unset (`accounts.E004`). Changing
   `POLICY_VERSION` later asks every user to accept again.


## Email through Gmail

A small script in the owner's Google account does the sending
(`tools/gmail_sender.gs`, called by `accounts/gmail_backend.py`). It holds one
permission, "Send email as you": it can't read mail. Every request is signed
with a key that is only in the script and in Render, and works once.

1. On script.google.com, signed in to the Gmail that should send, make a new
   project and paste `tools/gmail_sender.gs` over what's there. Save.
2. Choose `makeKey` and press Run. Allow it (Google warns that it hasn't
   checked the app, because you wrote it yourself). The log shows the key:
   put it in Render as `EMAIL_API_KEY`.
3. Deploy > New deployment > Web app. Execute as: Me. Who has access: Anyone.
   Put the address, which ends in `/exec`, in Render as `EMAIL_SCRIPT_URL`.
4. Set `EMAIL_PROVIDER=gmail` and `DEFAULT_FROM_EMAIL` to that Gmail.

Google allows 100 recipients a day. The script keeps the last 30 for password
resets and account deletions, so sign-ups can't use them up. When an email
can't go, the log says "Could not send a ... email" with one word: `bad_signature`
(the two keys differ), `not_the_script` (access isn't Anyone, or the permission
was removed), `daily_limit`, `gmail_refused` or `too_old`. After changing the
script, use Deploy > Manage deployments > Edit > New version, which keeps the
address. A web address of our own is the way past 100 a day.

## Chat encryption key

> **Warning: losing `CHAT_ENCRYPTION_KEYS` permanently loses every saved
> answer, Daily answer and Moment, and chat messages from before end-to-end
> encryption (`chat/keys.py`).** There is no recovery: not by us, not by Render, not from a
> backup, because backups hold only the encrypted text. Render is not a backup
> of the key. Keep your own copy outside Render, for example in a password
> manager, and update it whenever the key changes.

- **What it protects:** a leaked database, dump or backup doesn't reveal any
  of that text. **What it doesn't:** anyone with both the app's environment
  (the Render dashboard) and the database can read it. Newer chat messages
  are end-to-end encrypted and don't use this key at all.
- **If a key leaks, or to rotate routinely:**
  1. Generate a new key (command above) and save it in your password manager.
  2. Set `CHAT_ENCRYPTION_KEYS` to `new,old` (the new key first) and deploy.
     New messages use the new key; old ones still decrypt with the old one.
  3. Run `python manage.py rotate_chat_keys` (Render Shell). It re-encrypts
     every message with the new key and reports any it couldn't read.
  4. Set `CHAT_ENCRYPTION_KEYS` to just `new` and deploy.
- **If the key is lost:** existing messages show "This message can't be
  shown". Set a new key so new messages work; the old ones can't be restored.

There is no production data to carry over: the secret-word couples were test
data and that system has been removed. The PostgreSQL database starts empty.

## First deploy

1. Set `DATABASE_URL` to the new database's internal connection string. Keep
   the connection string private; enter it directly in Render's environment
   settings and never paste it into chat or source control.
2. Set the other dashboard variables (table above).
3. Deploy. The build installs dependencies and collects static files; the
   pre-deploy step runs `migrate`, which on an empty database creates the
   accounts, couples, game, play and chat tables and loads the 3,105 questions
   (the original 1,917, 150 approved Truth or Dare dares, and 1,038 of the
   owner's new questions).
4. Create an admin: `python manage.py createsuperuser` (email and password).
5. Run the checks below.

## After every deploy: checks

- `python manage.py check --deploy` has no errors. `accounts.W001` is expected
  while email is intentionally disabled; otherwise verify the provider and
  sending-address warnings (`accounts.W002`/`W003`), and resolve the remaining
  database, proxy and policy warnings (`game.W001`/`W002`, `accounts.E001`-`E004`).
- Retention cleanup runs at most once an hour on an app request, and daily
  from the purge trigger once it is set up. It is not run by the Render build
  or deploy. Check the latest "Daily purge" run in the GitHub Actions tab is
  green.
- `/privacy/` shows the contact address and no yellow notes; `/terms/` is not
  published (deferred).
- When email is configured: test password recovery end to end. While it is
  disabled, the app clearly states password recovery is unavailable.
- The site loads over HTTPS, and `/admin/` is not the admin path.
- Two browsers on the same couple: Next on one shows the question on the
  other (WebSockets work).
- Emoji Decoder on two phones: the same puzzle on both; a hint shows only
  on the phone that asked; the first right answer scores and both see it.
- Spaces: one person in a couple space and a friends space, in two tabs,
  sees each space's own chat, game and "Now playing"; a stranger opening
  either space's address (or a made-up one) gets the same "Not found".
- A new couple (Spicy by default: "Keep it sweet" off for both) first
  loading "Questions" mode sees 889 left, like an existing couple. With
  "Keep it sweet" on for either of them, 769 left (770 Sweet questions).
- In "Questions" mode, answer on one device: the other shows "<name> has
  answered." but not the answer, until it answers too.
- The build log shows "Mixed card types: 164 cards marked, 164 expected."
  (game 0013) and, on the first deploy with it, "Mixed rooms moved to the new
  Mixed game: N." (play 0004). A lower first number means cards edited in the
  admin; those play as plain questions.
- In Truth or Dare, answer a truth on one device: the other shows it straight
  away. On a dare, tap Done: the other shows "Yes, they did it" and "Not yet".
- Chat: a message sent on one device arrives on the other with an unread
  badge, and presence shows where the partner is. If chat says "Chat isn't
  set up on this server yet", `CHAT_ENCRYPTION_KEYS` is missing.

## Daily purge trigger

The app has no worker, and the free service sleeps when idle, so the hourly
request-time purge can be late. A scheduled GitHub Actions workflow
(`.github/workflows/daily-purge.yml`) runs once a day at 03:17 UTC and POSTs
to `/internal/purge/` with a secret token. The request wakes the service and
runs the same purge as `manage.py purge_deleted_accounts`.

How it's protected:

- The token is sent only in the `Authorization: Bearer` header, never in the
  URL (Render logs URLs), and compared in constant time. It never appears in
  logs, responses or deploy-check messages.
- Unset or shorter than 32 characters, the endpoint is off (404). A missing
  or wrong token also gets 404. POST only; no cookies or CSRF token involved.
- 5 attempts a minute. Until `TRUSTED_PROXY_COUNT` is set, every request
  reaches the app from Render's proxy, so all clients share **one** limit:
  someone hammering the URL can make the daily run get 429 for a while (curl
  retries for a few minutes, and the hourly purge still runs). Once
  `TRUSTED_PROXY_COUNT` is verified and set, the limit is per real client.
- At most one real run every 10 minutes; later calls answer "skipped". A
  failed run answers 500 and frees the slot so the retry can run it again.
- The answer is counts only, e.g. `{"accounts": 0, "couple_spaces": 1}`.
- The workflow has `permissions: {}`, uses no third-party actions, and reads
  the secret only into an environment variable. A non-2xx answer fails the
  job, and GitHub emails the repository owner.

Set up (once):

1. Generate a token on your machine:
   `python -c "import secrets; print(secrets.token_urlsafe(32))"`
2. Render: the web service, **Environment**, add `PURGE_TOKEN` with that
   value, save (Render redeploys).
3. GitHub: the repository, **Settings**, **Secrets and variables**,
   **Actions**, **New repository secret**: name `PURGE_TOKEN`, the same value.
   Optional: a repository *variable* `PURGE_URL` if the app's address changes
   (default `https://me-nd-you.onrender.com/internal/purge/`).
4. GitHub: **Actions**, **Daily purge**, **Run workflow**. The log ends with
   the counts; a red run shows the HTTP status.

Limits:

- GitHub can start scheduled runs late (sometimes by an hour or more) and
  may skip one under heavy load.
- **In a public repository, GitHub disables scheduled workflows after 60
  days without repository activity** (it emails a warning first). Re-enable
  it under **Actions**, **Daily purge**; any commit also resets the 60 days.
- To rotate the token, change it in Render and GitHub together. Between the
  two changes a run fails with 404, nothing else.

## Backups

- The selected free database plan has no backups. Database expiry or loss can
  permanently erase beta accounts and game data. For a plan with backups,
  verify the schedule and retention, and **take a manual backup immediately
  before any deploy that changes the schema**:

  ```bash
  pg_dump --format=custom --no-owner "$DATABASE_URL" > backup-$(date +%Y%m%d-%H%M).dump
  ```

- Before relying on backups, restore one into a throwaway database once
  (`pg_restore --no-owner -d <throwaway url> backup.dump`) to prove they work.

## Rollback

- **Code:** redeploy the previous commit (Render's rollback, **verify on the
  plan**). This is only safe if the newer migrations added things rather
  than removed them, so write migrations in two steps: add new columns or
  tables first, remove old ones in a later release.
- **Data:** restore the manual backup taken before the deploy. Anything
  written after that backup is lost, so take it right before deploying.

## Migration history notes

- `couples/migrations/0010_spaces.py` (spaces) adds the space kind, the
  membership's kind and last-opened time, and the new rules (one active
  couple space each; one membership per space), then drops the old
  one-space rule. Adding only; existing spaces are couple spaces.
- `game/migrations/0015_emoji_puzzles.py` adds Emoji Decoder's puzzles
  from `game/data/emoji_puzzles.tsv` and prints `Emoji puzzles: 514 in
  the bank (easy 184, medium 218, hard 112); 514 expected (easy 184,
  medium 218, hard 112).` in the build log. Adding only. It stops, adding
  nothing, if a hint gives its answer away or an emoji is used twice.
- `game/migrations/0014_question_audience.py` marks the questions for
  friends from `game/data/friends_audience.tsv` and prints `Audience: N
  questions marked for friends too, 1404 expected.` in the build log. A
  lower N means some were edited; they stay couples only.

- `game/migrations/0012_comfort_levels.py` marks the approved Sweet
  questions by their exact text and prints `Comfort levels: N questions
  marked Sweet, 1738 expected.` in the build log. A lower N means some
  questions were edited or removed; they stay Spicy (hidden from Sweet
  couples) until fixed. Reversing it removes only the new fields.

- `game/migrations/0001_squashed_0005_repair_questions.py` replaces
  `0001`-`0005`. Fresh databases (and PostgreSQL in particular) use only the
  squash; the original `0003` cannot run on PostgreSQL.
- Keep the original `0001`-`0005` files until no database is part-way
  through them (for example a local database still at `0003`).
- Databases created before `accounts.User` cannot be migrated in place;
  carry their game data over as described in the README.
