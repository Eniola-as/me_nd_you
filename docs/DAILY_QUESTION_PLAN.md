# Phase 3 plan: Daily Question

Status: **approved 2 Dec 2026; building from checkpoint 1 (§10).**

Agreed by the owner (1 Dec 2026): 04:00 day start in the space's time zone
with two-day windows; Daily Question saving uses the existing both-on "Save
our answers" switch; Sweet only by default; depth unlock at 10 + 10 days; a
new policy version with the final wording sent to the owner first.

Approved by the owner (2 Dec 2026): 19:00 default reminder; the §4.1
retention rule; the §5.1 trigger plan (GitHub hourly, measured for a week,
"ready" skipped when more than 3 hours late, no outside cron service without
approval); the question bank drafted by Claude as a TSV, loaded only after
the owner has reviewed and approved it.
Spec: docs/EXPANSION_PLAN.md §5.1 (Daily Question), §5.5 (turns and
notifications), §7 (consent rule), Phase 3 in §11.

## 1. What already exists and is reused

| Need | Already in the app |
|---|---|
| Answer hidden until both reply | Questions mode: `play.games` views send `partner_answer` only when `phase == "revealed"`; tests cover it |
| Opt-in saving | `play.history`: "Save our answers", off by default, saved only while **both** partners have it on, encrypted with the chat keys, `/answers/` page, delete, export |
| One-tap reactions | Questions reactions (`SavedReaction`) |
| Notifications | `notifications` app: in-app list + web push (VAPID), partner-worded texts for Couples and Friends |
| A daily server job | The GitHub Actions daily purge trigger (`/internal/purge/`, bearer token) |
| Content levels | `Question.level` (Sweet/Spicy) and `Question.audience` (couple only / friends too), comfort = the lower of the two players |

Missing: any notion of a user's time zone (the server runs in UTC), depth
levels, per-user notification times, and a scheduled sender.

## 2. What "one day" means (time zones)

**Proposal: every space has one "space day", in one time zone, that starts at
04:00 there. Each day's question stays open until the end of the next day.**

- **Space time zone.** Taken from the browser (`Intl.DateTimeFormat().resolvedOptions().timeZone`)
  of the person who created the space, the first time they open it after
  this ships. Either player can change it in the space's settings; both see
  it ("Your day starts at 4am Lagos time"). One zone per space keeps one
  shared question and one shared count.
- **04:00, not midnight**, so a late-night answer still counts for "today".
- **Open for two space days.** A question appears at 04:00 on day N and can be
  answered until 04:00 on day N+2. Players up to 24 hours apart, or who answer
  late, are never locked out. If a new question arrives while yesterday's is
  still unanswered by one of you, both show: "Today" and "Finish yesterday's".
  At most two are open at once.
- **What happens when it closes.** A lone answer is deleted unseen, as in
  Questions today. The day is recorded as "not both" for the rhythm count.
  There is no penalty and no message about it.
- **Each user also has a personal time zone** (also from the browser,
  editable in Settings). It is used only for that user's notification time,
  never for the space day.

Tests freeze the clock around 04:00, across DST changes (e.g. Europe/London
in March), and for two players 23 hours apart.

## 3. Answers stay hidden on the server until both reply

- Answers live in their own table (§8), with the text **encrypted** with the
  chat keys, as saved history is today.
- One function builds every view of a day for a viewer, as Questions does:
  `my_answer`, `partner_answered` (true/false), and `partner_answer` **only
  when both have answered**. Every channel uses it. That covers the JSON API,
  the rendered page (no answer in the HTML or in `data-` attributes),
  WebSocket messages (the partner's event says only "answered") and push
  and notification texts (never the answer).
- Before both have answered, a player cannot change the other's state and
  cannot read it through export: "Download my data" includes your own
  answers only, never an unrevealed partner answer.
- Tests check each channel byte-for-byte for the partner's answer text
  before the reveal (API, HTML, WebSocket frames, notification rows, push
  payloads, export), then check it is present after.

## 4. Opt-in saving for Daily Question answers

**Proposal: Daily Question uses the same "Save our answers" switch as
Questions, with the same rule: saved only while both partners have it on.**

Why the same rule:

- A Daily Question answer only makes sense next to the other's: Our Story
  and "one year ago…" show the pair. With per-person saving, a day where
  one opted in would show half a conversation.
- Each answer still belongs to its author. Both-on means nobody's words are
  kept unless that person agreed, which satisfies "only answers from players
  who opted in" (§5.1).
- One switch, one explanation, one line in the privacy notice. A second
  switch for the same idea would confuse.
- Either person turning it off stops saving at once. What is already saved
  stays until deleted, as now.

Separate from that, and **not part of Phase 3**: using your own answers to
build Who Knows Who Best questions is a **per-person** switch, off by default
(EXPANSION_PLAN §7), for Phase 4. It will work only on saved answers, so it
needs "Save our answers" on as well.

Spicy content is never saved, as today.

### 4.1 How long answers stay when saving is off (proposed rule)

**A revealed day stays visible for 24 hours after the reveal, or until its
question closes (§2), whichever is later. Then both answers and the reactions
are deleted.**

- The second answer can arrive minutes before the question closes. "Until it
  closes" alone could then show the reveal for only a few minutes, so 24 hours
  after the reveal is the minimum.
- The longest anything unsaved can live is about 3 days: the 2-day window plus
  24 hours.
- An unrevealed lone answer is still deleted unseen when the question closes.
- The page says so under the reveal: "These answers disappear tomorrow at
  4am. Turn on Save our answers to keep them."
- Deletion runs on any request and in the hourly job (§5.1), so it never
  depends on someone opening the space. The day's row (date, both answered)
  stays for the count in §6, with no answer text.
- Turning saving on while a revealed day is still visible saves that day, as
  Questions does for the current card.

## 5. Notifications

**At most 2 Daily Question pushes per person per day, across all their
spaces** (counted in the person's own time zone, midnight to midnight). Only
two kinds:

1. **"Today's question is ready"**, at the person's chosen hour (default
   19:00, their time zone), sent by the hourly job (§5.1). All their spaces
   with an unanswered question go in **one** push: "Today's question is
   ready" for one space, "Today's questions are ready in 3 spaces" for
   several. Spaces where they already answered aren't counted, and if every
   space is answered, nothing is sent.
2. **"Ada answered today's question. Your turn."** (partner did something),
   sent **at once**, from the partner's own request, the way chat pushes are
   sent now. That only applies between 08:00 and 22:00 in the recipient's
   time zone. Outside those hours it is held and sent at 08:00 by the hourly
   job, and dropped if the recipient has answered by then. Each space sends
   its own "your turn".

- **The cap.** Each push sent counts 1, whatever the kind or space. Once a
  person has had 2 today, anything else appears only in the in-app list,
  never as a push. The in-app list is not capped.
- **Settings per person:** Daily Question pushes on/off and the chosen hour.
  They sit with the existing notification switch.
- **No answers in pushes.** Push texts never contain question or answer
  text, and they're worded for Friends spaces too ("Your friend…").
- **Until a time zone is known.** A person whose time zone isn't known yet
  (they haven't opened the app since this shipped) gets the space's time zone
  for quiet hours and the reminder.
- **Chat pushes are unchanged.** They have no quiet hours today and that stays
  as is.

### 5.1 The hourly job (GitHub Actions)

`/internal/daily/` is token-protected, like `/internal/purge/`. Each run:

- sends "ready" pushes for people whose chosen hour has come and who haven't
  had one today;
- sends "your turn" pushes held since the night;
- deletes expired unsaved answers (§4.1).

It's **idempotent and catches up**: a late or doubled run never sends twice.
A "ready" push more than 3 hours late is skipped rather than arriving at
night.

**Facts checked on 1 Dec 2026:**

- **The repository is public.** GitHub Actions on standard runners is free and
  unlimited for public repositories, so minutes cost nothing. If it ever goes
  private, the free plan includes 2,000 minutes a month.
- **Minutes estimate.** GitHub rounds each job up to a whole minute.
  - Daily purge: 30 runs, about 30 minutes a month.
  - Hourly job: 24 × 30 = 720 runs. Most take under a minute; a run that has
    to wake the sleeping free Render service can take 1–2 minutes. That's
    about 720–1,440 minutes a month.
  - Total: about **750–1,500 minutes a month**. Free while public, and inside
    2,000 even if private.
- **Waking the server.** The hourly run wakes the free Render service up to
  24 times a day, about 6 hours of instance time a day, inside Render's
  750 free hours a month.
- **Problem 1: scheduled runs are very late.** The daily purge is scheduled
  for 03:17 UTC, but its last four scheduled runs started between 11:39 and
  13:28 UTC, 8 to 10 hours late. An hourly reminder can't depend on that.
- **Problem 2: the daily purge has never run.** All four runs failed with "The
  PURGE_TOKEN repository secret is not set." (repo Settings → Secrets and
  variables → Actions). This is separate from Phase 3, but the 30-day
  deletion promise depends on it.
- **Proposed handling:**
  - Build the job so the trigger source can change. Start with the GitHub
    hourly schedule, off the hour (e.g. minute 23), and log how late each run
    is.
  - Measure it for a week after the purge secret is set.
  - If runs are often more than 1 hour late, move the trigger to **Render
    Cron Jobs** when you move to paid hosting. A free external cron service
    is the other option, but it's a new third party (it would send only the
    token, no personal data) and needs your approval and a privacy-notice
    line.
  - "Your turn" pushes inside allowed hours never depend on the job.
- GitHub turns off scheduled workflows in public repos after 60 days without
  repository activity; the workflow comment says how to turn it back on.

**Update, 2 Dec 2026 (owner's decisions):**

- **Measured:** the daily purge's scheduled runs started 8.4 to 17.7 hours
  late (27 Nov to 1 Dec), and the 2 Dec run hadn't started 16.6 hours after
  its slot. The hourly workflow can only run once it's on `main`, so its own
  lateness is measured from the first week live.
- **Backup trigger, option A (built, checkpoint 7b):** the first request to
  the app after each hour starts the same job in the background (the account
  purge's pattern), so it never slows the request. One run at a time in the
  process, whether started by traffic or GitHub; a held "your turn" is
  claimed before it's sent, so the two can't both send it.
- **Option B, later:** a Render Cron Job calling `/internal/daily/` hourly
  ($1 a month minimum per cron service, billed by the second) when the
  owner moves to paid hosting. No accounts or billing until then.
- **First week live:** log how many "ready" reminders are sent and how many
  are skipped as more than 3 hours late (`ready` and `ready_skipped_late` in
  each run's log line; aggregate counts only), alongside the trigger's
  `late_minutes`.

## 6. The kind streak

- **Days connected:** the total number of space days on which both of you
  answered. It only ever goes up. It is never reset and there is no "current
  streak" that can break.
- **Weekly rhythm:** "4 of the last 7 days", shown as 7 dots.
- No loss messages, no "don't break your streak", no guilt notifications.
  Neither count is ever pushed.
- Stored as one small row per space day (date, question, both-answered time),
  kept after the answers are deleted. It holds no answer text. It's deleted
  with the space or the account.

## 7. Couples vs Friends, and depth levels

- **New question set** `daily`, loaded from a reviewed file
  (`game/data/daily_questions.tsv`) by an add-only data migration, the way
  the other banks are loaded. I'll draft about 200 questions for your review
  before loading. Fields: text, audience (couple only / friends too), level
  (Sweet/Spicy), **depth 1–3**, topic tag.
- **Friends spaces** get only questions marked "friends too", never romantic
  ones. This is enforced in the query on the server, with a test.
- **Sweet only by default:** Daily Question is a public-facing ritual that
  arrives by notification, so the proposal is Sweet questions only in v1,
  even for Spicy couples. Say if you want Spicy days for couples who both
  chose Spicy.
- **Depth unlocks gradually:** start at depth 1. Depth 2 joins after the space
  has 10 days where both answered at depth 1, and depth 3 after 10 more at
  depth 2. Mostly the current depth, sometimes lighter. The thresholds are
  settings, not constants.
- **No repeats** in a space until the bank for its audience, level and depth
  runs out. Your own custom questions are not used in v1.

## 8. Models, migrations, tests

New and changed models. Each migration is add-only and reversible, checked on
SQLite and PostgreSQL.

| App | Change |
|---|---|
| accounts | `User.time_zone` (IANA name, blank = not known yet); `User.daily_push` (bool, default on); `User.daily_push_hour` (0–23, default 19) |
| couples | `Couple.day_zone` (IANA name) |
| game | `Question.depth` (1–3, null for other modes); `"daily"` added to modes; data migration loading the reviewed TSV (reverse removes only those rows) |
| play | `DailyDay` (couple, date, question, opened_at, both_answered_at; unique couple+date); `DailyAnswer` (day, author, body encrypted, answered_at; unique day+author); `DailyReaction` (answer, user, emoji; one each) |
| play (history) | Saved Daily Question days reuse `AnswerRecord` / `SavedAnswer` (card key `d:<id>`), so `/answers/` and export show both games together |
| notifications | New kinds `DAILY_READY`, `DAILY_ANSWERED`; a `pushed_on` date + count per user for the cap (or derived from Notification rows, whichever is simpler) |

Endpoints: a daily page in each space (`/s/<uuid>/daily/`), its API
(answer, react, view), the hourly `/internal/daily/`, and time-zone
capture (a small POST from the page).

Tests (written first, failing first):

- Day boundaries: 03:59 vs 04:00, DST weeks, two players 23 hours apart, open
  for two days then closed, lone answer deleted.
- Hidden answers: every channel in §3, before and after the reveal.
- Saving: both on → saved, encrypted, in `/answers/` and export; one off → not
  saved, deleted at close; Spicy never saved; turning off keeps what's saved.
- Notifications: max 2 per user per day, quiet hours, "ready" skipped after
  answering, "your turn" dropped if already answered, several spaces → one
  push, no answer text in any push, Friends wording, trigger token required.
- Streak: totals never go down; 7-day dots; nothing pushed about it.
- Content: Friends never get couple-only; Sweet-only default; depth unlocks
  at the thresholds; no repeats until exhausted.
- Data lifecycle: rows deleted with space close (30 days), account
  deletion and purge; export contents.
- Full SQLite gate on every commit; PostgreSQL once at the end of the
  feature; browser check on two phones.

## 9. Privacy notice changes (new version, everyone re-confirms)

You'll get the final wording to read before it ships. The notice needs to add:

1. Daily Question answers: encrypted, hidden until both answer, deleted when
   the day closes unless both of you turn on "Save our answers".
2. Saved answers now include Daily Question days. Same switch, same deletion
   and export.
3. Time zones: your browser's time zone is stored to set your notification
   time, and the space's time zone sets "the day". Either player can see and
   change the space's.
4. Days-connected counts: dates and whether both answered, no answers, kept
   until the space or account is deleted.
5. Notifications: at most two Daily Question pushes a day across all your
   spaces, what they say (never your answers), quiet hours 22:00–08:00, and
   that the hourly reminder job runs on GitHub's servers and sends only a
   trigger, never personal data.
6. How long unsaved answers stay: 24 hours after the reveal or until the
   question closes, whichever is later (§4.1).
7. `POLICY_VERSION` bump. The consent screen changes only in the version and
   the lines above.

## 10. Build order (checkpoints, each committed and reported)

1. Time zones (user + space) and the "space day" function, with its tests.
2. Daily models, migrations, question loading (after you approve the questions).
3. Answer / reveal / react flow with the hidden-answer tests; the daily page.
4. Saving through "Save our answers"; `/answers/` and export.
5. Notifications, the cap and the hourly trigger.
6. Kind streak display.
7. Privacy notice wording for approval, version bump.
8. PostgreSQL gate, two-phone browser check, report. No push without your OK.

## 11. The seven decisions

| # | Decision | Recommendation | Status |
|---|---|---|---|
| 1 | "One day" | 04:00 in the space's time zone, each question open two space days | **Agreed** 1 Dec |
| 2 | Saving Daily Question answers | The existing both-on "Save our answers" switch | **Agreed** 1 Dec |
| 3 | Content level | Sweet only by default | **Agreed** 1 Dec |
| 4 | Notification cap | 2 pushes per person per day across all spaces, "ready" pushes combined into one | **Decided** 1 Dec (§5) |
| 5 | Reminder hour and quiet hours | Default reminder 19:00 in the person's time zone, changeable in whole hours. "Your turn" only 08:00–22:00, otherwise held to 08:00. Early evening is when couples are most often both free; 22:00–08:00 keeps nights quiet. | **Approved** 2 Dec |
| 6 | Depth thresholds | Depth 2 after 10 both-answered days at depth 1, depth 3 after 10 more; settings, not constants | **Agreed** 1 Dec |
| 7 | The question bank | I draft about 200 questions for review in a TSV, as with earlier imports. Proposed split: 120 depth 1, 50 depth 2, 30 depth 3, with about 140 marked "friends too", all Sweet. You review and drop or reword; only approved rows are loaded. | **Approved** 2 Dec: Claude drafts; nothing loaded before the owner's review |

§4.1 (retention) and §5.1 (trigger) were approved on 2 Dec 2026. Nothing is
open except the owner's review of the question bank and, at checkpoint 7, the
privacy-notice wording.
