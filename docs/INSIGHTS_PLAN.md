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

## 7. Build order (after Phase 3)

1. Counter and activity-day models, middleware, purge of old rows; tests
   that nothing personal beyond (user, date) is stored and that rows go
   after 35 days and with the account.
2. The `/insights/` view: superuser-only 404 for everyone else, noindex,
   no-store; tests.
3. Figures and SVG charts.
4. Privacy-notice line in the next policy version (with the owner's
   final wording).
