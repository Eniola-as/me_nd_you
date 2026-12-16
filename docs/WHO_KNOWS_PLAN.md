# Who Knows Who Best v1: plan (Phase 4, approved; being built)

Source: docs/EXPANSION_PLAN.md §6 (game), §7 (consent for Daily-answer
questions), §11 Phase 4. Drafted 11 Dec 2026; every decision answered by
12 Dec (see "Decisions" at the end).

## 1. What already exists, and what can be reused

**Nothing of this game exists yet.** No code, template, data or test
mentions it.

**"Guess Together" (`play/games/guess_together.py`) is not part of it.**
It's the engine Emoji Decoder runs on: both players guess *the same hidden
item*, with tries, a timer, hints, "So close!", a 🔥 streak and a double
final item. In Who Knows Who Best each player answers *about themselves*
and guesses *the other's* answer: there's no shared hidden item, no tries
and no typing to check against an answer. Bending Guess Together to fit
would tangle Emoji Decoder. So this is a new game module that sits beside
it and reuses the shared pieces:

| Piece | Reuse |
| --- | --- |
| `play_style.py` | Yes: `RACE`/`TEAM`, labels, `ROUNDS_PER_GAME = 3`, `stars()`, `title_for()`, `next_milestone()` with `TITLE_MILESTONES = (10, 50, 200)`, `is_new_best()`, `leader()`, `relative()`. **Not used:** `award()` (first right gets full, second gets half: here you're guessing different things), the 🔥 streak (it resets, see §8), the double final item, hints and "So close!". |
| The "choose style" start screen | Yes, as its own step, same look. The logic is in Guess Together's `choosing` phase today. I'd move that small part into a shared helper both games call, with Emoji Decoder's tests unchanged. |
| `StyleRecord` (scoreboard) | Yes, as is: one row per space and game (`game="who_knows"`): `best_round` (Team up), `solved`, `badges`, Race wins and ties. **No migration** (until 13 Dec: the bet round adds `best_bet_round`, play migration 0009). The badge rule (`badges_earned`) is Emoji Decoder's own, so this game gets its own badge function. |
| `GameRoom` / `RoomEvent`, versioned actions, request ids, reconnect and state recovery | Yes, as every game uses them. |
| The question bank (`game.Question`) | No: its rows are open prompts with no options or answers. A small new model, like `EmojiPuzzle`, loaded from a TSV in `game/data/` by a data migration that prints expected counts in the build log (the same pattern as the packs). |
| Audience (`couple_only`/`friends_ok`/`friends_only`) and comfort levels | Yes: the same fields and the same filtering. |
| Saved Daily answers (`AnswerRecord` with card `d:<day>`, `SavedAnswer`) | Yes, for §6. They exist only while both members have "Save our answers" on, and only after both answered and saw the reveal. |
| Insights | Nothing to do: rounds are already counted per game and style (`rounds:<game>:<mode>`, `rounds_style:<game>:<style>`). That's covered by the live notice ("how often each game is played"). |

## 2. Scoring, exactly (written before building)

Shape (from §6): 3 rounds × 10 questions = 30. Easy 1, medium 2, hard 3.
**Each round's questions add up to 20 points**: 3 easy, 4 medium and 3 hard
in Predict and Rank It, and 2 easy, 6 medium and 2 hard in About me (see
below). **A player's most is 50 a game, Team up's 100** (decided 12 Dec,
see "Totals and the maximum"). No timer, no hints, no double final, no
streak.

One round per type, always in this order: **Round 1 About me, Round 2
Rank It, Round 3 Predict My Answer** (approved 11 Dec as About me, Predict,
Rank It; rounds 2 and 3 swapped 13 Dec so that round 3, the bet round, is
choice questions only; see "Round 3 is the bet round" below and Decision 12).
The section headings below keep the original numbering.

Every seed question is **structured** (the player taps options; nothing is
typed), so a match is an exact comparison of option ids, with no text
matching and no judgement calls. The only exception is the Daily-answer
questions (§6), and those are settled by one tap from the person they're
about.

Nothing anyone submits is shown until every submission the question needs
is in. Then the server reveals and scores it once (§7, "scored once").

### Round 1: About me, the spotlight (approved 11 Dec)

- Each question is about **one** person, taking turns: "This one's about
  Tolu". The first subject is picked at random from the game's seed, and
  then it alternates, so each of you is in the spotlight 5 times.
- The question: "Go-to order at a buka?" with 2 to 4 options. About me
  questions are written without "you" or "your", so the same text works for
  both screens: the subject sees "About you", the guesser "About Tolu".
- The subject picks their own answer and the other picks a guess, at the
  same time. Neither sees the other's pick until both are in.
- **The guesser's points = the question's points if the guess equals the
  subject's answer, else 0.** The subject scores nothing on their own
  question.
- **Difficulty mix: 2 easy, 6 medium and 2 hard** (20 points), split so
  each subject gets 1 easy, 3 medium and 1 hard. Each of you can score at
  most **10** in this round, from the 5 questions where you guess. The
  usual 3:4:3 mix can't be split into two equal halves, so this round uses
  its own mix.

### Round 2: Predict My Answer, both at once (approved 11 Dec)

- The question: "₦10 million lands in your account. First move?" with 2 to
  4 options.
- **Each of you submits two things at once:** your own answer and your
  prediction of theirs. The reveal shows all four together: your answer,
  their answer, your prediction and their prediction.
- **Each player's points = the question's points if their prediction equals
  the other's own answer, else 0.** Both can score on the same question.
- Mix 3 easy, 4 medium and 3 hard: each of you can score at most **20**.

### Round 3: Rank It

- A list of exactly **4** items, for example "Rank these Saturday plans":
  owambe, movie night, sleep, football.
- Both at once, like Predict: you rank them for yourself, and you rank them
  the way you think they ranked them.
- **Your points:**
  - The question's full points if your predicted order is exactly their order.
  - Otherwise half, rounded up, if your predicted #1 is their #1.
  - Otherwise 0.
- So hard (3) gives 3, 2 or 0; medium (2) gives 2, 1 or 0; easy (1) gives 1 or 0.
- Why not points per item in the right place: with 1 to 3 points per
  question that rounds badly and is hard to explain. "Whole order, or at
  least their top pick" is one sentence on the rules card. (Approved
  11 Dec.)
- Mix 3 easy, 4 medium and 3 hard: each of you can score at most **20**.

### Daily-answer questions (spotlight questions inside Round 1, see §6)

- Shown as: "This one's about Tolu. Daily Question, 3 Nov: 'What's your
  dream holiday?' What did Tolu answer?" Only the *other* player guesses,
  by typing a short answer. Tolu doesn't answer again.
- At the reveal, Tolu's saved answer is shown and **Tolu taps "Got it" or
  "Not quite"**. Got it scores **2 points** (medium) for the guesser.
- If the typed guess equals the answer after the same normalising Emoji
  Decoder uses (case, accents, punctuation, spaces), it counts with no tap.
- They always come in pairs (one about each of you), so Race stays fair.
  Each one takes the place of a medium spotlight question about the same
  person, so each subject's 1 easy, 3 medium and 1 hard stays the same.
- At most 2 pairs a game. None at all unless *both* of you have eligible
  answers.
- If Tolu doesn't tap, the question stays open, and the round can't end
  until it's settled. The server records Tolu's tap once. Tolu can't change
  it, and the guesser can't tap.

### Totals and the maximum (reworked 11 Dec)

| Round | Each player's most | Team up's most |
| --- | --- | --- |
| 1 About me (spotlight) | 10 | 20 |
| 2 Rank It | 20 | 40 |
| 3 Predict My Answer (bet round) | 20 + 10 hearts | 40 + 20 hearts |
| **Game** | **60** (50 without hearts) | **120** (100 without hearts) |

- **Race:** each player's score is their own points. Most points wins the
  game, and the result is added to the Race record (wins and ties).
- **Team up:** one shared score, which is both players' points added
  together. You try to beat your best round. The best round is a round's
  shared score, so a Predict or Rank It round can reach 40 and About me 20.
- **Stars** for a round or a game: `stars(score, possible)`, where possible
  is the most from the table (for example 10 for one player in About me).

**The maximum: 50 a player, 100 for Team up (decided 12 Dec, option (a)),
in question points.** The bet round's hearts go on top (13 Dec): **60 a
player, 120 for Team up**, and stars use that.

### Round 3 is the bet round (decided 13 Dec)

The full rules are in the Claude Doc "Who Knows Who Best: the bet round";
the code is `play/games/bet.py`, shared with Emoji Decoder.

- Round 3 (Predict My Answer) only. Each player has **10 hearts** and puts
  0 to 3 on a question ("How sure?": Just a guess 1, Pretty sure 2, I know
  this one 3) in the same submission as the answer and prediction. No bet
  counts as 0.
- Right adds the question's points plus the hearts; wrong takes the hearts
  off. The round's score never drops below 0. A question that is skipped or
  never settles costs no hearts. Leftover hearts are worth nothing.
- Race: each player has their own hearts. Team up: each bets their own, and
  the score is shared.
- Bets stay on the server until the reveal (API, page and socket), and are
  never written to the room's history.
- "Perfect round" counts question points only: a right answer with no
  hearts still counts.
- The scoreboard keeps the best bet round apart: `StyleRecord.best_bet_round`
  (play migration **0009**, additive, `db_default=0`). `best_round` keeps
  rounds 1 and 2, and bet rounds are only compared with bet rounds.
With spotlight questions, each of you guesses on only 5 of Round 1's 10
questions, so the §6 "60 points per player" can't hold alongside easy 1 /
medium 2 / hard 3 and 10 questions a round. Points per difficulty and round
length stay exactly as in §6, and Round 1 is the lighter warm-up round. The
alternatives (spotlight questions counting double, or 20 spotlight
questions) were turned down.

## 3. Race and Team up per round type

- **About me (spotlight):** both styles make sense.
  - **Race:** only the guesser can score, and the turns alternate, so each
    of you gets the same 5 chances worth the same 10 points. The screen
    says "Tolu's turn to guess".
  - **Team up:** the guesser's points go to the shared score. The subject
    can't help: their answer stays hidden until the guess is in, so there's
    no hinting.
- **Predict My Answer and Rank It (both at once):** both styles make
  sense. Race is "who reads the other better". Team up is "how well do we
  know each other, together", and both predictions can add to the shared
  score on the same question.
- Honest note: in this game you never work on the *same* thing, because
  each of you guesses the other. So Team up can't share tries or a hint as
  in Emoji Decoder. It's the same play with **one shared score and a best
  round to beat**, and the screens talk about "you two" instead of "you vs
  them". Nothing about any round type stops either style.
- **Default style: Team up** (approved 11 Dec). Either player can switch on
  the start screen, as in Emoji Decoder.
- **Live or turn-based:** both work. There's no timer. You can answer while
  the other is away, and the reveal waits until they've answered. **No new
  notifications in v1** (approved 11 Dec).
- **Moving on from a reveal (CP3):** either player's Next moves on, so
  nobody waits twice for the same question. The last reveal stays on the
  next question's screen for both ("Last one"), so whoever wasn't there
  still sees it, and every question is in the round summary.
- **"How to play" text** is a draft in the game module, for your wording at
  CP4.
- **Screens (CP4):** the game plays on Emoji Decoder's screens (the style
  choice with its shelf, the top bar, How to play, the ⋯ menu, the reveal
  and the round's and game's end), with one new screen for the question:
  the question on the card, "This one's about …" for spotlight questions,
  the options as Would You Rather's buttons, and Send. Rank It is four taps
  in order (a second tap takes one out). No sounds or confetti in v1. The
  game picker tile reads "Who Knows Who Best · How well do you know each
  other?". All wording on these screens is a draft for your approval.

## 4. Scoreboard

- **"Solved"** = a question where **at least one of you guessed right**,
  counted once per question. A spotlight question has one guesser, so it's
  solved when that guess is right. That's up to 30 a game, the same rule as
  Emoji Decoder's "puzzles solved by either player". It only ever goes up,
  in both styles.
- **Titles** at 10, 50 and 200 solved (play_style milestones), shown as on
  Emoji Decoder. Approved 11 Dec:
  - 10: **"Getting Warmer"**
  - 50: **"Mind Readers"**
  - 200: **"Know You By Heart"**
- **Badges** are earned once and kept, by either player, in either style:
  - **"Perfect round":** full points on every question in a round, by
    either player: in Rank It that means the exact order, not only the top
    pick (owner, 12 Dec). A top pick alone still counts as solved.
  - **"Spot on":** a Rank It list predicted in the exact order.
  - **"Deep cut":** a hard Predict My Answer or Rank It question where
    *both* of you guessed right. It needs two guessers, so spotlight
    questions don't count.
- **Best round** (Team up) and the **Race record** (wins and ties), as in
  Emoji Decoder.
- Kept by the existing rules: until the space is deleted. Never reset,
  never pushed, never compared with other spaces.

## 5. The seed bank

- **Size: 240 reviewed questions to start** (approved 11 Dec, written by
  your reviewer). That's at least 4 full games in each kind of space before
  anything repeats.
  - **The minimum for each kind of space**, counting every row it can get:
    | round | easy | medium | hard | total |
    | --- | --- | --- | --- | --- |
    | About me | 8 | 24 | 8 | 40 |
    | Predict My Answer | 12 | 16 | 12 | 40 |
    | Rank It | 12 | 16 | 12 | 40 |
  - About me needs more medium questions because its round is 2 easy, 6
    medium and 2 hard.
- **Couples vs Friends:** a couples space gets `couple_only` and `friends_ok`
  rows. A friends space gets `friends_only` and `friends_ok` rows. The
  loader refuses the bank if either kind of space falls below the table.
- **Comfort:** **Sweet only** in v1 (approved 11 Dec), so the comfort
  setting never blocks it. Spicy rounds can come later as a pack.
- **Showing options:** About me and Predict options are shown in the file's
  order. Rank It items are shuffled for each game, so the starting order
  doesn't nudge anyone.
- **Difficulty**, for a start of about 7 in 10 right:
  - easy: most people would know this about their partner or friend
  - medium: needs some attention
  - hard: a detail, or a close call
  We tune it after real data (the Insights page can show the share right
  per difficulty, from totals only, if you want that later).
- **Repeats:** no question repeats in a space until that space's eligible
  bank for the round type runs out. Then it starts over, reshuffled (the
  same rule as Emoji Decoder). If a difficulty runs short, it's filled from
  the nearest one.
- **Format:** one TSV, `game/data/who_knows_seed.tsv`, UTF-8, one row per
  question. Columns:

  | column | values |
  | --- | --- |
  | `ref` | stable id: `WK-A-001` (About me), `WK-P-001` (Predict), `WK-R-001` (Rank It); never reused |
  | `round` | `about` / `predict` / `rank` |
  | `audience` | `couple_only` / `friends_ok` / `friends_only` |
  | `difficulty` | `easy` / `medium` / `hard` |
  | `category` | one of a fixed list (in the reviewer's file) |
  | `text` | About me: no "you" or "your" (the screen adds "About you" / "About Tolu"). Predict and Rank It: written to "you". |
  | `options` | 2–4 options for about/predict, exactly 4 for rank, separated by ` | ` |
  | `note` | optional reviewer note; never shown |

  The full spec for the reviewer, with an example row per round type, is
  in `Downloads\me_nd_you_review\WHO_KNOWS_TSV_FORMAT.md`.

  A loader test refuses the file if a row breaks the rules:
  - wrong option count
  - duplicate options
  - duplicate or near-duplicate questions
  - an unknown value
  - "you" or "your" in an About me question
  - a `ref` that doesn't match its round
  - a `ref` reused, or changed after it shipped
  - fewer questions than the minimum table for either kind of space

## 6. Questions from Daily answers

They're used only when **all** of these are true:

- the answer is a **saved** Daily Question answer (`AnswerRecord` with
  `d:<day>`), which exists only while both members have "Save our answers"
  on, and only after both answered and the reveal happened;
- it is from **this space**;
- its author has turned on the per-person switch below;
- it is the author's **own** answer. A question is only ever about the
  person who wrote the answer.

**The switch (approved 11 Dec).** A second, **per-person** switch in the
space's Settings, **off by default**, shown only when saving is on:

> **Use my saved Daily answers in Who Knows Who Best**

The partner can see whether it's on, as with saving. That follows §7,
which says building quiz questions from Daily answers is "opt-in per
person, off by default". "Save our answers" is a both-on switch whose
stated purpose is your history, so it isn't enough on its own.

More rules:

- Only Daily answers of 3 to 60 characters are used, because a long answer
  can't be guessed. Answers to explicit questions are never used. Answers
  are never edited or summarised.
- A deleted saved answer (or turning saving or the switch off) removes it
  from future games at once. A game in progress keeps the copy it already
  showed until that game ends, and then it goes.
- Nothing from one space ever appears in another.

**As built (CP6, 12 Dec).**
- The switch is `Membership.daily_in_quiz` (couples 0014), set from the
  space's Settings under "Save our answers", and shown only while saving is
  on for both. Settings text (a draft for your wording): "Who Knows Who Best
  can ask <name> about your own saved Daily Question answers: only in this
  space, and only answers you've both already seen. Short answers only (3
  to 60 characters), used exactly as you wrote them. Turning it off takes
  them out of the game at once." "Download my data" has your choice.
- Eligibility is checked again when each question's turn comes
  (`play.who_knows_daily`), so a deleted answer, or saving or the switch
  turned off, is skipped even in a round already picked. Only Sweet Daily
  Question cards are used: never Questions cards, never explicit ones.
- The question shows "Daily Question · 3 Nov · 2 points" above the card.
  The guesser types (at most 100 characters); the person it's about sees
  "<name> is guessing what you answered." A guess that matches after
  normalising is settled at once. Otherwise both see the answer and the
  guess, the person it's about is asked "Did <name> get it?" (Got it /
  Not quite), and the other sees "Waiting for <name> to say if you got
  it…". No Next until it's settled.
- The copy of the answer is in the game only while its question is played
  and its round's results are shown; switching games drops it (and an
  unsettled guess), and it's read again on return.

## 7. Checkpoints, migrations, notice, tests

Each checkpoint follows the usual rules: TDD, the full gate, one commit, a
report, then stop.

1. **CP1: Bank model and loader.**
   - `game.WhoKnowsQuestion`: ref, round, audience, difficulty, category,
     text, options (JSON), level (Sweet), active.
   - The TSV loader and its validation tests, with a 15-row test fixture
     only. Real content comes as its own commit once you've approved it.
2. **CP2: Scoring (pure functions).** About me, Predict and Rank It, plus
   Race and Team totals, stars, solved and badges. Every rule in §2 and §4
   gets its own test, including the maximum per round and per game.
3. **CP3: The game's state machine** (`play/games/who_knows.py`):
   - the start screen with its own style step (shared helper; Emoji
     Decoder's tests pass unchanged)
   - submitting your answer and guess, the reveal, and round summaries
   - final results and "Play again", with no repeats
   - hidden-until-reveal and duplicate-scoring tests
4. **CP4: Screens.** In the existing look: the start screen, answering,
   the reveal, the round summary and final results, and an entry on the
   game picker. JS tests, and phone screenshots for your approval.
5. **CP5: Scoreboard.** The `StyleRecord` updates, titles and badges,
   applied once per round under a row lock, as Emoji Decoder does.
6. **CP6: Daily-answer questions.** Eligibility, the per-person switch (if
   approved), its Settings text, export ("Download my data") and deletion.
7. **CP7: Privacy notice and bump.** Your approved wording, then one
   PostgreSQL run, then the deploy checklist.
8. **Content:** the seed-bank commit after your review. It's a data
   migration that prints "Who Knows Who Best: N loaded (…); expected N" in
   the build log.

**Migrations.** All of them only add things, with `db_default` set, so the
old version still serving during a deploy keeps working:

- `game 0023_who_knows_question`: the model.
- `game 0024_load_who_knows_seed`: the data, loaded when the content is
  approved.
- `couples 00xx_daily_in_quiz`: one boolean on the membership, default
  false, only if you approve the switch.
- `play`: **none**. `StyleRecord` and `GameRoom` already fit.

**Privacy notice impact.** One bump, at CP7. I'll draft the exact wording
for you then.

- **What we collect, Games:**
  - in Who Knows Who Best, the options you pick for yourself and your
    guesses, and, for Daily-answer questions, the typed guess and the
    author's Got it / Not quite;
  - kept only until the game ends (or is reset, switched or the space
    closes), like Emoji Decoder guesses.
- **Scoreboard:** generalise the Emoji-Decoder-only sentence so it covers
  both games.
- **Who can see it:** your answers and guesses are shown to the other
  person after the reveal of each question, never before.
- **Your saved answers** (only with the switch): "If you turn on 'Use my
  saved Daily answers in Who Knows Who Best', the game can ask the other
  person about your saved Daily Question answers, only in that space and
  only answers you've both already seen."
- **Download my data** includes the switch.
- A new version, so everyone agrees again.

**Tests, besides the per-checkpoint ones above:**
- server-side hiding: no answer or guess in any API response, HTML,
  WebSocket message or state sent to the other player before the reveal
- the same submission twice, or two at once, scores once
- reconnecting mid-round restores the exact state
- friends spaces never get `couple_only` rows
- Daily-answer questions are never built from:
  - an unsaved answer
  - an answer from another space
  - an answer whose author has the switch off
  - an explicit question's answer
  - an answer that was deleted
- the full gate and one PostgreSQL run before the push

## 8. Same rules as before

- **The look** is kept: the same cards, buttons, colours and type as Emoji
  Decoder. No redesign.
- **The "choose style" screen** is its own step, before the first question.
- **No streak that resets:** no 🔥 in-a-row count in this game. Every count
  shown only goes up.
- **No pushes about scores**, results or the scoreboard.
- **No comparing spaces:** no leaderboards, no "better than X% of couples".
- **All existing games and modes stay** as they are.

## Decisions

Owner's answers, 11 Dec 2026:

1. Fixed round order: About me, then Predict My Answer, then Rank It. **Yes.**
2. About me and Predict must play differently. About me is the spotlight
   (one subject per question, alternating; only the other guesses).
   Predict is both at once (your answer and your prediction; the reveal
   shows all four). **Reworked above (§2, §3).**
3. Rank It scoring as written. **Approved.**
4. Default style: **Team up.**
5. No new notifications in v1. **Yes.**
6. A separate per-person switch, "Use my saved Daily answers in Who Knows
   Who Best", off by default. **Yes.**
7. Titles: **Getting Warmer, Mind Readers, Know You By Heart.**
8. Seed bank: **240, Sweet only.** Your reviewer writes it to the format
   in `Downloads\me_nd_you_review\WHO_KNOWS_TSV_FORMAT.md`.

Owner's answer, 12 Dec 2026:

9. The maximum: **(a) 50 a player, 100 for Team up.** Points per difficulty
   and round length stay as in §6.
10. Rank It: a top pick alone counts as **solved**, but **"Perfect round"
    needs full points on every question** (the exact order in Rank It).
11. The loader compares emoji-only options as written (WK-A-080 stays).

Owner's answers, 13 Dec 2026 (the bet round):

12. Round order: **swap rounds 2 and 3**, so the game is About me, Rank It,
    Predict My Answer, and round 3 Predict is the bet round. This replaces
    Decision 1's order. The bank minimums, the 20/20 maximums and "Spot on"
    stay as they are. (The bet plan's "the final question doubles points"
    doesn't apply here: this game has no double final.)
13. The best bet round is a **new field with a migration**:
    `StyleRecord.best_bet_round`, `db_default=0` (play 0009).
14. The privacy notice is a **separate checkpoint after** the build: bets
    and `best_bet_round` (which is in the data export) get worded then, with
    a policy bump.
