# Product decisions

Recorded decisions for Me & You. Each entry says what was decided, the
behaviour to build, and anything still open.

## 1. Secret-word couples (removed 2026-10-27)

The original secret-word sessions had no real users: the only couples were
the owner's test data. Instead of moving them over to accounts, the whole
secret-word system was removed: the secret-word login and pages, its APIs and
WebSocket relay, the browser-driven game, and the claim and retirement flow
that had been built for the transition. Migration `game.0007` deletes any
secret-word couples with their custom questions and play history;
`couples.0004` drops the claim links. Everyone now plays with an account in a
couple space, on the server-held game engine.

## 2. Display names (decided; build before public launch)

- Each account has a display name (1-40 characters, not unique), chosen at
  registration and changeable on an account page.
- Partners see each other's display name, never the email address. Login
  emails stay private to their owner (and admins).
- Existing accounts without a name are asked for one at their next sign-in;
  until then the partner sees a neutral placeholder ("Your partner"), never the
  email.

## 3. Leaving a couple (decided: safe, non-destructive; details proposed)

- Leaving needs an explicit confirmation step (a second screen that names the
  consequence), is a POST with CSRF protection, and is rate limited.
- Nothing is deleted. The couple, its custom questions and game history stay
  in the database.
- Proposed rule for what happens: when one member leaves, the couple is
  **closed** for both members. Both memberships end, pending invitations are
  revoked, live game rooms are closed, and each person can start or join a new
  couple. A closed couple's private content (custom questions, history) is
  never shown to a future partner of either person.
  - Why close it for both: a couple's custom questions can be intimate. If the
    remaining member could invite someone new into the same space, that new
    person would see them.
- Rejoining a closed couple is not offered at first; an admin can restore it.

Open: confirm the "closes for both" rule.

Update (2026-10-28): closed spaces are no longer kept forever. A closed
space, with everything in it, becomes eligible for permanent deletion 30
days after closing; cleanup may be delayed while the beta is idle. Until
cleanup an admin can restore it and each member can download their data.
Both members get a neutral closure email when email delivery is enabled and
an in-app notice (section 6).

## 4. Questions mode: private answers and a reveal (decided 2026-10-27)

Questions mode keeps its name and its questions (550 plus the couple's
custom questions) and adds optional private answers:

- Answering is optional. Next works at any time, so couples can still just
  talk.
- An answer is never sent to the partner's browser before both have
  answered; the server enforces this. Until then the partner only sees
  "<name> has answered."
- You can change your answer until the reveal. Answers are 1-500
  characters, checked by the server.
- If Next is pressed before both have answered, the lone answer is deleted
  unseen. If someone leaves or reloads, their answer waits on the server.
- Answers are not kept. Next, Reset and closing the couple delete them from
  the database; answer text is never written to the game history.
- Saved answer history, if both partners turn it on (§10). (Reactions to a
  revealed answer were added with chat, see §5; they are deleted with the
  answers, or saved with them.)

## 5. Private chat, presence and reactions (decided 2026-10-28)

- **Where:** a floating icon, bottom-right, on the play page, space page and
  mode menu. It opens a panel over the page (the whole screen on phones)
  with an unread badge. The icon must never cover game buttons, so on phones
  the page scrolls above a strip kept for it.
- **Who:** only the two members of the couple. Membership is checked on every
  message, and closing the couple or resetting a password cuts chat off at
  once.
- **History:** saved. The last 50 load first, then older on request. Each
  partner can delete their own messages for both of them (the row is
  removed), never the partner's.
- **When a couple closes:** messages are hidden from everyone, including the
  admin pages, and come back if an admin restores the couple. Pre-launch adds
  permanent deletion 30 days after closing.
- **Limits:** 1,000 characters per message; 30 messages per minute per person.
- **Unread badge:** a stored "last read" marker per member. The partner is
  never told (no read receipts).
- **Presence:** "Online", "Playing <mode>", "In your space", or "Last seen 5
  min ago", with one stored last-seen time per member. **Typing indicator:**
  yes, never stored.
- **Reactions:** WhatsApp-style. A quick row (❤️ 😂 😮 😢 🙏 👍 🔥) plus "+" for
  any single emoji, checked on the server. One per person per item,
  changeable or removable. On chat messages and on revealed Questions
  answers (deleted with the answers). Your own reaction shows at once and
  is undone if the server refuses it.
- **How it feels (decided 2026-12-24, "match Instagram's chat"):** messages
  by one person sit together, a time shows only after a pause of an hour or
  on a new day, and Seen shows once, under your last message. Touch:
  double-tap for a heart, hold for react, reply, copy and delete, swipe
  right to reply, swipe left for the times. Computers: buttons beside a
  message on hover. On phones the keyboard opens only when you tap the box,
  and the chat fills the part of the screen above it. The bar with arrows
  and a tick that iPhones put on the keyboard can't be removed by a web app.
- **Encryption:** message text is encrypted at rest (Fernet), with keys from
  `CHAT_ENCRYPTION_KEYS`, never from the repo or `SECRET_KEY`. It is not
  end-to-end encryption. Reactions are not encrypted. Losing the key loses
  the messages (docs/DEPLOYMENT.md).
- **Out of scope for now:** images, voice notes, read receipts, editing,
  push notifications, search, link previews. Later: end-to-end encryption,
  an app lock, disappearing messages.

## 6. Pre-launch privacy (decided 2026-10-28)

- **Age:** a required "I confirm I'm 18 or older." box at sign-up; no birth
  date. Asked once.
- **Consents (NDPA 2023, GAID 2025):** separate, required, never pre-ticked
  boxes for the terms and privacy policy, intimate and sensitive content, and
  data stored and processed outside Nigeria. Each is stored with its time and
  `POLICY_VERSION`; a new version asks again. Existing accounts accept on
  their next request (pages redirect, the API answers 403, sockets refuse).
  Withdrawing consent means deleting the account; the profile lists consents
  with their dates and says so.
- **Policy pages:** `/privacy/` and `/terms/`, linked from every page;
  contact address from `PRIVACY_CONTACT_EMAIL`. The Outfit font is
  self-hosted, so no page contacts Google.
- **Download my data:** JSON with the account, consents, the couple's custom
  questions (marked yours where known: authors are recorded from this
  release), your own chat messages (decrypted) and reactions, never the
  partner's. Includes viewer-specific game progress for open or recently
  closed spaces, including only the exporter's private answers. Password
  required; 3 an hour per account.
- **Account deletion:** password and a confirmation box. Closed at once
  (inactive, signed out everywhere, couple space closed for both), with a
  confirmation email when email delivery is enabled. Signing in within 7
  days cancels. After that, the account and everything the user wrote is
  eligible for permanent deletion. Cleanup runs at most hourly when the app
  receives a request, so deletion may take longer while the beta is idle.
- **Closed spaces:** eligible for deletion 30 days after closing. Both
  members get the approved neutral in-app notice and, when email delivery is
  enabled, the neutral email: never who closed it, why, the partner's name
  or any content. Cleanup may be delayed while the beta is idle.
- **Purging:** no worker; at most hourly in the app when it receives a
  request. `purge_deleted_accounts` can also be run manually.
  Update (2026-11-26): plus a daily GitHub Actions trigger calling the
  secret-protected `/internal/purge/` (docs/DEPLOYMENT.md). The policy keeps
  its "eligible for deletion" wording until the job has run cleanly for a
  week; then the firm 30-day deadline returns (owner's decision).

## 7. Public-signup beta (decided 2026-10-29)

- **Scope:** a public-signup beta; the owner will share the URL with a small
  group of reviewers, but registration is not technically restricted. The
  polished Terms of Use and full legal review are deferred; the full
  privacy-policy draft and the terms stay unpublished. The 18+ gate, four
  required consents and privacy information stay. `/privacy/` is a short beta
  privacy notice that identifies unconfirmed facts without guessing.
- **Consent texts:** (1) 18 or older; (2) "I've read the beta privacy notice
  and understand Me & You is a beta."; (3) intimate content, saying exactly
  what is encrypted (chat) and what isn't (answers, custom questions) and how
  long each is kept; (4) data outside Nigeria, naming Render. Account email
  delivery is disabled until a provider is configured; any future provider
  must be disclosed before use and trigger renewed consent.
- **Email:** no provider is configured for the beta. Production refuses to
  send through the console/logs; verification, password recovery and email
  notices are unavailable. Public sign-up remains enabled, so users must keep
  their passwords safe.
- **Shared mode:** the couple has one mode, shown on every member page. The
  first mode starts at once; after that, either partner can request a switch,
  the other must accept, and nothing changes while it's pending. Declined
  keeps the mode. Every mode keeps its own progress; leaving a mode deletes
  its unrevealed answers and picks. Both partners are told in the app (no
  push notifications yet).
- **Turns:** Truth or Dare and Challenges are turn-based (unlimited skips);
  Questions, Spicy Only and Would You Rather keep simultaneous private
  answers and picks; Mixed plays each card its own way (§9).
- **Would You Rather:** private picks, revealed together, never kept
  (Next, Reset and closing clear them).
- **Adding a prompt:** Truth or Dare asks Truth or Dare; other modes add to
  the current mode; Mixed asks for a real category (never "Mixed"). The server
  enforces this, and a prompt must belong to the couple's current mode.
- **New questions:** 1,038 of the owner's 1,040 imported as normal questions
  (397 and 398 left out as near-duplicates); the file stays so the comfort
  feature can mark them Sweet.
- **PWA:** installable; offline shows an offline page; nothing personal is
  cached on the device.
- **Deploy safety:** with `DEBUG` off, `check --deploy` errors on a draft
  policy version, unresolved placeholders in the published notice, or a
  missing privacy contact.

## 8. Comfort levels: Sweet and Spicy (decided 2026-10-28 and 2026-11-26)

- **Two levels:** Spicy is explicit or sexual content; Sweet is everything
  else. The 2,067 original questions and dares use the owner-approved
  classification (`game/data/sweet_spicy_classification.tsv`, 700 Sweet);
  the 1,038 imported questions are all Sweet, so 1,738 Sweet in all.
  Anything unclassified, including a question edited in the admin, counts
  as Spicy.
- **Whose setting:** each partner sets their own on the couple space page;
  the couple plays at the lower of the two. Pages say only "Playing at:
  Sweet", never whose setting it is, though with two people a partner can
  sometimes tell (the privacy notice says so).
- **Defaults:** members from before comfort levels are Spicy, so nothing
  changed for them; new members start at Sweet, including someone joining
  an existing space.
- **Enforced on the server** in every mode: decks, Truth or Dare pools,
  Challenge piles, Mixed, Would You Rather and private answers only hold
  cards at or below the level. Spicy Only needs Spicy; below it the tile is
  locked with "Spicy Only opens when you both choose Spicy."
- **Changing mid-game:** lowering replaces a card on screen above the new
  level straight away for both (its answers or picks go with it) and
  forgets a "previous question" above it. Raising mixes the newly allowed
  cards into the unplayed part of open games. Dropping below Spicy while
  playing Spicy Only switches the couple to Questions; Spicy Only keeps its
  progress for later, and a pending request for it is cancelled.
- **Custom questions:** the author picks Sweet or Spicy, defaulting to the
  couple's level. Questions from before comfort levels count as Spicy until
  reviewed: the space page says "You have N custom questions to review"
  and lists them with a keyword-rule guess already chosen. The author
  confirms; either partner may when the author isn't known.
- **Download my data:** your own setting and each custom question's level.
  Your own custom questions are always included; your partner's only at or
  below the couple's level. Spicy Only's saved progress is left out while
  the couple plays below Spicy.
- **Later:** the same levels will keep intimate content out of Friends
  spaces (docs/EXPANSION_PLAN.md).
- **"Keep it sweet" (decided 2026-11-28; replaces the Sweet/Spicy choice
  and the defaults above):** in Settings each partner has one switch, "Keep
  it sweet" ("Hide adult content. If either of you turns this on, you both
  play sweet."), off by default: new members start at Spicy, everything
  allowed including Spicy Only (couples 0011 changes only the default; no
  stored setting changes). If either has it on, the couple plays Sweet, as
  before. "Playing at: Sweet" shows only while it's on, and so does the
  "custom questions to review" banner (the list stays in Settings). A new
  custom question still defaults to the level the couple plays at: Spicy,
  or Sweet while the switch is on. Spicy Only's lock note: "Spicy Only opens
  when neither of you has Keep it sweet on." Friends spaces are unchanged:
  always Sweet, friends_ok questions only, and no switch.

## 9. Truths, dares and Mixed Mode (decided 2026-11-26)

- **Truths** (Truth or Dare, and Mixed): the player whose truth it is types
  an answer for the partner, or taps "Said it out loud". A typed answer is
  sent once, with no editing, and the partner sees it straight away; both
  can react with one emoji each. It goes when the card moves on (the next
  draw, Next, Reset), when the mode is left and when the space closes, and
  is never in the game history. Nothing is saved.
- **Dares and challenges** (Truth or Dare, Challenge Mode, Mixed): the
  player taps Done; the partner says "Yes, they did it" or "Not yet", which
  sends it back. Skip works until the partner says yes.
- **Nothing waits:** whoever's turn it is can always draw the next card
  (in Mixed, either partner presses Next). Over an unfinished truth, dare or
  challenge the page asks "Move on anyway?" first. An offline partner gets
  a push; there's no timer and no automatic yes, since nothing is scored.
- **Notifications** never include any text: "Your partner answered their
  truth." (typed answers only), "Your partner says they did it. Did they?",
  "Your partner says not yet.", "Your partner confirmed it." In the app they
  name the partner. All are read once the card moves on.
- **Mixed Mode:** every card plays its own mode's way: a plain question is
  answered by both and revealed together, Would You Rather is picked by both,
  a truth or dare or challenge as above. The type comes from stored data,
  never the text. The 250 Mixed bank cards got their kind from the
  owner-approved `game/data/mixed_card_types.tsv`: 93 truths (the "Truth:"
  cards and the "Tell me…"/"Describe…" prompts), 50 dares (the "Dare:" cards
  and 24 unprefixed actions), 21 challenges and 86 plain questions.
- **Turns in Mixed:** truths, dares and challenges belong to one player at a
  time and alternate; the first goes to a random player. Questions and Would
  You Rather are for both and use up no turn. Only a card's player can Skip
  it: it goes to the end of the deck, and the same player gets the next
  truth, dare or challenge. Existing Mixed games kept their deck and place.

## 10. Saved answer history (decided 2026-11-26)

- **Opt-in, for both:** each partner turns "Save our answers" on or off on
  the space page, and sees the other's choice ("You: on · Ben: off").
  It's off for everyone at first; cards are saved only while both have it
  on. Turning it off stops saving and keeps what's saved.
- **What's saved:** Questions mode only. A card once both answers are
  revealed: the question's text as it was, its level, both answers with
  who wrote each, and the emoji reactions until the card moves on. A lone
  answer is still deleted unseen on Next. Nothing in the game history,
  notifications or the admin.
- **Encrypted** with the chat keys (`chat.crypto`, `CHAT_ENCRYPTION_KEYS`);
  `rotate_chat_keys` re-encrypts saved cards too. Without a key nothing is
  saved, never in plain text. Not end-to-end: the server holds the key.
- **Seen at** `/answers/` by both partners, newest first. Spicy cards stay
  hidden (not deleted) while the couple plays at Sweet.
- **Deleting:** either partner deletes a card, or all of them (after
  ticking a box), for both. Records are kept until deleted.
- **Download my data:** your own answers always; a card in full (with your
  partner's answer and the reactions) only at or below the couple's level.
- **Accounts and closing:** deleting your account deletes your answers and
  reactions when it is purged. A closed space's cards can't be opened, are
  in each member's download during its 30 days, and are deleted with it.

## 11. Settings, and tap feedback (decided 2026-11-27)

- **Settings page** (`/settings/`): Game (How spicy?, Save our answers,
  custom questions to review), Notifications (this device, Vibration),
  Account (your name, sign out), Privacy & data (consents, Download my
  data, the privacy notice) and Danger zone (leave the couple space, delete
  the account, with the same confirmations). The old profile page
  redirects there; old links and forms keep working.
- **Space page:** both names with the partner's live status ("Online",
  "Last seen 5 min ago"), Play together, a bell with the unread count that
  folds open the notifications, a Settings link and "How Me & You works";
  plus the invite and join steps until there's a partner, and any notices.
- **Press feedback** on every button, button-styled link, mode tile and the
  card: a quick press-in. With the phone's "reduce motion" on, it only
  darkens; the card's flip is left as it is (owner's choice).
- **Vibration** (Android; iPhones don't allow it, so they get the press
  only): a 10 ms tick on every tap and a 25 ms pulse when answers or picks
  are revealed or a dare or challenge is confirmed while you're on the
  page. A Vibration switch in Settings, on by default, kept on each device.

## 12. Replying to a chat message (decided 2026-11-27)

- **On phones:** swipe a message right. It slides with a reply arrow; past
  the catch point it vibrates where supported, and letting go starts a
  reply. Up and down stays a normal scroll. **On computers:** a reply
  arrow on hover, and "Reply" next to "React".
- **Above the typing box:** "Replying to {Name}" (or "yourself") with a
  short preview and an ✕; Escape cancels a reply before closing the chat.
- **The sent reply** shows a small quote (whose it is and its first line).
  Tapping it scrolls to the original and highlights it, loading older
  messages if needed; if it's gone: "Message no longer available".
- **Stored:** only a link (the earlier message's id), never a copy of its
  text, so encryption and deletion are unchanged. The quote is worked out
  when shown, and only ever from the same chat. A reply must be to a
  message in the same couple space; one to a message deleted meanwhile is
  refused: "That message was deleted." (other couples' ids get the same
  answer, so nothing leaks).
- **Notifications** never quote; **Download my data** has each message's
  `reply_to` id only. The privacy notice is unchanged for now; a line about
  replies is queued for the next policy version (added in beta-2026-11-28-1).

## 13. Spaces: several per person, couple or friends (decided 2026-11-27)

- **Kinds and limits:** each person can be in one couple space and up to
  five friends spaces at once. Two people per space.
- **One space per pair:** the same two people never share a second space,
  of either kind. The invitation is refused: "You already share a space with
  {Name}. Two people can share only one space." Checked with both people's
  rows locked, so two crossed invitations accepted at once still make one.
- **Joining:** a friends space never closes anything. A second couple space
  still asks to confirm and then closes only the old couple space.
- **Addresses and security:** every page, API and socket names its space:
  `/s/<id>/…`, `/api/s/<id>/…`, `/ws/s/<id>/…` (the id is the space's random
  UUID). One resolver (`couples.access.space_for`) checks the visitor is an
  active member of that open space on every request and connection; a
  space that doesn't exist, has closed, or is someone else's gets the same
  404 (the same bytes), and a socket is refused the same way.
- **Getting around:** `/spaces/` lists your spaces (with how many
  notifications are new in each) and starts or joins one; each space page
  links to it. Old addresses (`/space/`, `/modes/`, `/play/`, `/answers/`,
  `/settings/`) and sign-in open the space you opened last, never one that
  has closed or that you left, else the hub.
- **Per space:** presence, typing, the mode banner's notices, "Seen" and
  push are per space: a friend never learns where you are in your couple
  space. Push in a friends space says "Your friend…", never names.
- **Friends content:** the owner classified the 1,738 Sweet questions
  (`game/data/friends_audience.tsv`: 1,404 friends_ok, 334 couple_only).
  A friends space gets only friends_ok bank questions and its own, plays at
  Sweet (no setting), and never has Spicy Only. Saved answers work the same.
- **Words:** "your friend" and "friends space" in a friends space; a couple
  space keeps its wording, including the approved closure notices.
- **Account deletion** closes every space the account is in.

## 14. Emoji Decoder (decided 2026-11-28)

- **The race:** both players see the same emoji puzzle; the first correct
  guess scores. Three tries each, and a "Give up" each; the answer shows
  only when someone solves it or both have given up or run out of tries.
  Two right answers at the same moment score once (the server takes the
  first; the page resends a guess that arrived stale).
- **Points:** easy 2, medium 3, hard 4. A hint costs 1 in round 1 and 2
  after; a correct answer always scores at least 1; giving up or running
  out scores 0. A hint is shown only to the player who asked.
- **Rounds of 10, getting harder:** round 1 is 5 easy, 4 medium, 1 hard;
  every rematch 5 medium, 5 hard; Reset goes back to round 1. No puzzle
  repeats until the eligible bank runs out; a difficulty that runs short
  is filled from the nearest one. The round ends with every puzzle, who
  got it, the winner and a rematch.
- **Guesses:** compared without case, accents, punctuation, extra spaces or
  a leading "a", "an" or "the", against the answer and its listed
  alternatives; no guessing at typos. Typed guesses are seen only by their
  writer and go when the puzzle moves on, and are never in the history.
- **Puzzles:** the owner's 514 (`game/data/emoji_puzzles.tsv`: 184 easy,
  218 medium, 112 hard; categories include Words, Nollywood, TV and
  Brands, shown as written). Friends spaces get only those for friends
  (476: 169 / 203 / 104); "Keep it sweet" leaves out the 2 Spicy ones.
  The load stops if a hint gives away its own answer or if an emoji is
  used twice (skin tones and variation marks aside). No notifications
  during play.
