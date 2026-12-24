# Plan: private Insights page (after Phase 3)

Status: **approved by the owner on 2 Dec 2026, including the privacy-notice
wording in §6. Not built: it's built after Phase 3 (the Daily Question) is
done.**

## 1. Access

- `/insights/`, a normal Django view. Not linked from any page, not in the
  sitemap or service worker, not in the admin.
- Only for a signed-in **superuser**. Everyone else, signed out or not,
  gets the same plain 404 as any unknown address: no redirect to sign-in,
  so the page's existence isn't revealed.
- `<meta name="robots" content="noindex, nofollow">`, an `X-Robots-Tag:
  noindex` header, and `Cache-Control: no-store`.
- Read-only: no forms, no exports, no drill-down to any person or space.

## 2. What it shows (aggregates only)

Never any chat message, answer, guess, reaction text, custom question,
name, email or space id. Every number is a count or a rate.

| Section | Figures | Source |
|---|---|---|
| Users | total; new per day; active today, last 7 days, last 30 days | `User.date_joined`; activity days (§3) |
| Visits | page views per day; visits (signed-in) per day | daily counters (§3) |
| Spaces | open Couple vs Friends; created per week; closed per week | `Couple` |
| Invitations | created vs accepted per week; acceptance rate | `Invitation.created_at / used_at` |
| Games | rounds played per mode per day | existing game events (`RoomEvent`, kept already), counted by mode and date |
| Daily Question | days opened, both-answered rate, reactions per revealed day | `DailyDay` (kept without text); a nightly snapshot of reaction counts, since reactions are deleted with the answers |
| Returning | 7-day and 30-day return rates | activity days (§3), computed nightly |
| Push | devices with notifications on; people with Daily pushes on | `PushSubscription`, `User.daily_push` |

Small numbers: with few users, a figure like "1 active today" can point to
a person. The page shows counts only and never lists who; it's for the
operator alone.

## 3. Counting "active" and "visits" with as little data as possible

- **Page views:** a daily counter row per day (`date`, `metric`,
  `count`), incremented by middleware on successful HTML page loads.
  No IP address, no user, no path, no user agent, no referrer. API
  calls, static files and sockets are not counted.
- **Active users and visits:** one row per signed-in person per day they
  used the app: (`user`, `date`) and nothing else. It's written at most
  once a day per person (a flag in their session stops repeat writes).
  "Active today/7/30 days" and the return rates are counted from these
  rows.
- **Signed-out visitors** are counted only as page views. No cookie,
  session or identifier is created for counting, so no consent banner is
  needed for it.
- **No third-party analytics**, no fingerprinting, no IP logging for
  counting.

## 4. How long raw data is kept

- Activity days (`user`, `date`): **35 days**, then deleted by the daily
  purge, after the night's totals (active counts, return rates) are saved
  as numbers. Deleted at once with the account.
- Daily counters and nightly totals: numbers only, no personal data;
  kept **2 years**, then deleted.
- Everything else on the page is read from data the app already keeps,
  with its existing retention.

## 5. Charts

Server-drawn inline SVG (simple bars and lines, built in a small template
tag), in the app's existing style. No chart library, no JavaScript needed,
no new dependency.

## 6. Privacy notice line (draft, for approval)

> **Usage counts.** We count how Me & You is used in total, for example
> how many people use it each day, how many pages are opened and how often
> each game is played, so we can keep it running and improve it. These are
> totals, not a record of what you do: we don't record which pages you open
> or your IP address for this. To count active and returning users we note
> the days you used the app and keep that for 35 days. Nothing you write is
> ever counted or read for this, and we use no third-party analytics or
> advertising trackers.

## 6a. Owner decisions, 4 Dec 2026 (checkpoint plan approved)

1. History is kept as plain daily totals saved by the nightly job (new
   users, spaces created/closed, invitations created/accepted, rounds per
   game and mode, Daily days opened/both answered). Live tables are read
   only for "right now" figures (total users, open spaces, push).
2. Daily Question reactions are counted when added: a dated counter, no
   user stored.
3. Retention bullet for "How long we keep it", approved wording:
   > **Usage counts:** the days you used the app are kept for 35 days, and
   > deleted when you delete your account. The totals contain nothing about
   > you and are kept for 2 years. Cleanup runs when the app is in use, so
   > deletion may run up to a day later when nobody is using the app.
4. Activity days are included in "Download my data", and the Settings
   description says so.
5. Past totals are backfilled from kept data on the first run, marked
   "may undercount".

**Built in CP2:** game rounds are counted as they happen, like reactions
(`rounds:<game>:<mode>`): a card game's round is its card moving on
(`next`, Truth or Dare `choose`, Challenges `draw`); an Emoji Decoder round
when it ends. The game history can't show when a puzzle round ends, and a
live count survives purges. The backfill reads card games' past rounds
from the history; past puzzle rounds aren't backfilled.

**Visit sources (added 4 Dec).** A page opened with `?ref=<value>` counts a
visit under `visits_from:<source>`: `tiktok`, `instagram`, `whatsapp`, `x`,
anything else `other`. With no cookie or session: the landing, sign-in and
sign-up pages carry the source on in their links and a hidden sign-up field
as `?from=<source>` (not counted again), and a successful sign-up adds one
to `signups_from:<source>`. A visitor who wanders off those pages loses the
source, so sign-ups by source can undercount. Shown as "Where visitors came
from". The §6 notice doesn't name link sources; a wording change is
proposed to the owner before CP5.

## 6b. Redesign, 4 Dec 2026 (owner's spec and answers)

Four pages, each superuser-only with the same plain 404 for everyone else:
`/insights/` (Overview), `/insights/people/`, `/insights/growth/`,
`/insights/play/`. A 7/30-day switch (`?range=7|30`, anything else 30) that
the tabs keep. No scripts; bars are CSS, each chart with "Highest / Latest"
and a folded "See numbers" table. Every CP1–CP4 figure kept.

New figures, as approved:
- **From visit to playing.** Signed-out page views shown on their own line
  (page loads, not people: no % from them). The funnel itself: Signed up
  (accounts made in the range, still here) → Joined a space with someone
  (in a space that has had a second member) → Played a first game (in such
  a space where a round was played or an Emoji Decoder puzzle solved), each
  with "% of previous". Computed live; no new data.
- **Time to pair.** People who signed up 7 to 7 + range days ago: the share
  first in a space with someone within 7 days, and the median wait. From
  sign-up times and membership join times; no new timestamp. Spaces purged
  after closing undercount it.
- **Opens from the home screen.** The manifest starts the installed app at
  `/?src=pwa` (`"id": "/"` unchanged, service worker cache v9); each such
  open adds 1 to the dated counter `opens:home_screen`. No share card (there
  is no honest denominator). iPhone installs made before the deploy aren't
  counted until re-added; the page says so.
- **Emoji Decoder by style.** Dated counter
  `rounds_style:emoji_decoder:<race|team>`, added when a puzzle round ends.
  Starts at zero, no backfill.
- The deploy date for both new counters is recorded once by migration
  insights 0002 (`Milestone`), and the pages show "Counted from <date>".

## 7. Build order (after Phase 3)

1. Counter and activity-day models, middleware, purge of old rows; tests
   that nothing personal beyond (user, date) is stored and that rows go
   after 35 days and with the account.
2. The `/insights/` view: superuser-only 404 for everyone else, noindex,
   no-store; tests.
3. Figures and SVG charts.
4. Privacy-notice line in the next policy version (with the owner's
   final wording).

## 8. Admin site and where people get stuck (owner, 24 Dec 2026)

The owner approved the drawing of a new admin site at `/insights/` ("where each
users get stuck should be recorded so we will be able to fix bug").

- **Pages:** Today (what needs you, four numbers, first visit to first game),
  Stuck, one problem, People, one person, Games, Health. The earlier pages of
  totals moved to `/insights/numbers/`, unchanged. Access is as in section 1.
- **What is noted** (`insights/steps.py`, `static/js/trail.js`): for someone
  signed in who agreed to the notice that says so (`beta-2026-12-24-3` or later): the
  screens they open, the buttons they press by the button's own name in the
  code, errors, kind of phone, and when. Under a code (Trail), never beside a
  name or email. Never anything written, drawn or sent, and no IP address.
- **Stuck** means: Broken (an error), Nothing happened (three quick taps that
  change nothing), Lost connection (two drops in three minutes), Left halfway
  (worked out: sign-up opens without a sign-up, a link unopened for a day, a
  game opened by three or more people who finished no round).
- **Kept** 30 days, or until the account goes. In the person's own download.
- **Looking someone up** needs their email address, and each look-up is noted.
- A problem marked as fixed comes back by itself if it happens again.
- At most 200 steps a person a day.
