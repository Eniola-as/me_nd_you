"""Guess together: both players guess the same item, in Race or Team up
(play.games.play_style). Emoji Decoder is the first game played this way;
a game supplies its items and rounds (pick_round), its answer check
(check), its points, its timer (seconds), its hint cost and what both may
see of an item (public). Everything else is here.

Phases: the start screen ("choosing": either player picks the style, both
see it live, the last pick before Start wins), then each item: "guessing"
until it ends, a "reveal" card for 3 seconds (or until both tap Next),
and "round_over" after the last item. Three rounds make a game. When an
item or reveal ran out with nobody online, or an item is about to start
while the other player isn't in the space (`present`, from the service),
the item waits on "ready" (owner, 2026-11-28): its timer starts when
both tap Ready, or when one starts without the other.

Race: each player has their own tries; the first correct gets full
points and a second correct half; hints and guesses are private; an item
ends when each player has solved it, given up or run out of tries.
Team up: the tries are shared, as are one hint and one award; guesses and
the hint are seen by both; ending early needs both to give up.

Round 3 is the bet round (play.games.bet; owner, 2026-12-13): each item
opens with a 5-second look ("betting": the item's public part, no timer),
when each player bets 0 to 3 hearts on solving it, once (Race: their own
10 a round), or either sets the pair's one bet (Team up: a shared 10, the
last pick stands). The timer starts when the look ends, or once everyone
in the space has bet; no bet is 0. Points and hearts land together at the
item's end: solved, the points as ever (second place half, the final
doubled, the hint's cost) plus the hearts; not solved, minus the hearts;
the round's score never below 0. Hearts are spent only when the item
ends, so one skipped (taken out of the bank) costs nothing. In Race the
other's bet is never sent before the reveal. A round's possible score
counts the 10 hearts.

The timer is the server's: a deadline in milliseconds, set from the time
the service passes in (never the browser's). A guess after it is
refused; `settle` ends an expired item or reveal on the next read or
action, whoever is online. The answer is never in what a player is sent
before the reveal, and typed guesses stay only until the item moves on."""

import random

from . import ActionInvalid, as_source, new_seed
from . import bet
from . import play_style as ps

MAX_GUESS_CHARS = 100
CHOOSING, GUESSING, REVEAL, READY, ROUND_OVER = "choosing", "guessing", "reveal", "ready", "round_over"
BETTING = "betting"  # The bet round's look, before the timer.
LOOK_MS = 5_000
TEAM_KEY = "team"  # Team up's one budget in hearts_left.
CORRECT, CLOSE, WRONG = "correct", "close", "wrong"
SLOTS = ps.SLOTS


def _zeros():
    return {slot: 0 for slot in SLOTS}


def _players():
    # hearts: this item's bet (Race); bet: whether they've picked (both styles).
    return {slot: {"guessed": 0, "wrong": 0, "close": 0, "gave_up": False, "place": None, "points": 0,
                   "hint": None, "hearts": 0, "bet": False} for slot in SLOTS}


class GuessTogetherGame:
    shows_names = True
    uses_clock = True  # play.services passes `now` and calls `settle`.
    default_style = ps.RACE
    tries = {ps.RACE: 3, ps.TEAM: 5}

    # The scoreboard's rules (play.services records each finished round).
    badge_names = ps.BADGE_NAMES

    def solved_count(self, results):
        return ps.solved_count(results)

    def badges_earned(self, results):
        return ps.badges_earned(results, getattr(self, "hardest_kind", None))

    # What each game supplies.
    def pick_round(self, cards, number, used, rng):
        """(this round's item keys in play order, the updated "used" list)."""
        raise NotImplementedError

    def check(self, card, text):
        """CORRECT, CLOSE or WRONG; None when the text can't be a guess."""
        raise NotImplementedError

    def points(self, card):
        raise NotImplementedError

    def seconds(self, card):
        raise NotImplementedError

    def hint_cost(self, round_number):
        raise NotImplementedError

    def kind(self, card):
        """What a replacement item should match (play.comfort)."""
        raise NotImplementedError

    def public(self, card):
        """What both may see of an item while it's being guessed."""
        raise NotImplementedError

    # The game.
    def start(self, cards, seed):
        return self._choosing(seed, self.default_style, used=[], previous=None)

    def _choosing(self, seed, style, used, previous):
        return {
            "seed": seed, "phase": CHOOSING, "style": style, "style_by": None,  # Who picked it (None: the default).
            "previous_style": previous,  # Before a Reset: a change is shown to the other player.
            "style_notice": None, "round": 1, "puzzles": [], "kinds": {}, "index": 0, "used": used,
            "scores": _zeros(), "team": 0, "totals": _zeros(), "team_total": 0, "possible": [],
            "streaks": _zeros(), "team_streak": 0, "round_scores": [], "results": [],
            "players": _players(), "guesses": [], "hint": None, "ready": {slot: False for slot in SLOTS},
            "current": None, "seconds": None, "deadline": None, "reveal_until": None, "outcome": None,
            "away": False,  # Ran out with nobody online: the next item waits on "Ready?".
            # The bet round's: hearts not yet spent (Race by slot, Team up one budget), Team
            # up's shared bet on this item and who set it last, and when the look ends.
            "hearts_left": None, "team_hearts": 0, "team_hearts_by": None, "look_until": None,
        }

    def apply(self, state, action, actor_slot, cards, payload=None, seed=None, now=None, present=None):
        """`present`: the slots whose players are in the space right now
        (None: don't check)."""
        payload = payload or {}
        slot = str(actor_slot)
        seed = seed if seed is not None else new_seed()
        if action == "reset":
            return self._choosing(seed, state["style"], state["used"], previous=state["style"])
        phase = state["phase"]
        if phase == CHOOSING:
            if action == "style":
                return ps.pick_style(state, slot, payload.get("style"))
            if action == "start":
                return self._round(state, cards, 1, now, seed, new_game=True, present=present)
        elif phase == ROUND_OVER:
            if action == "next_round":
                if state["round"] >= ps.ROUNDS_PER_GAME:
                    raise ActionInvalid("That was the last round: start a new game.")
                return self._round(state, cards, state["round"] + 1, now, seed, new_game=False, present=present)
            if action == "new_game":
                if state["round"] < ps.ROUNDS_PER_GAME:
                    raise ActionInvalid("Finish this game first.")
                return self._round(state, cards, 1, now, seed, new_game=True, present=present)
        elif phase == REVEAL:
            if action == "next":
                ready = dict(state["ready"], **{slot: True})
                new = dict(state, ready=ready)
                # Both tapped Next: both are here, whatever presence says.
                return self._advance(new, cards, now) if all(ready.values()) else new
        elif phase == READY:
            if action == "ready":
                ready = dict(state["ready"], **{slot: True})
                if all(ready.values()):
                    return self._on_puzzle(state, as_source(cards), state["index"], now)
                return dict(state, ready=ready)
            if action == "start_alone":  # "Start without them", after a confirm on the page.
                return self._on_puzzle(state, as_source(cards), state["index"], now)
        elif phase == BETTING and action == "bet":
            return self._bet(state, slot, cards, payload, now, present)
        elif phase == GUESSING and action in ("guess", "hint", "give_up"):
            return self._play(state, action, slot, cards, payload, now)
        elif phase == GUESSING and action == "bet":
            raise ActionInvalid("The timer has started: bets are closed.")
        if action in ("style", "start", "next_round", "new_game", "next", "ready", "start_alone", "guess", "hint",
                      "give_up", "bet"):
            raise ActionInvalid("Not now.")
        raise ActionInvalid("Unknown action.")

    def _round(self, state, cards, number, now, seed, new_game, present=None):
        source = as_source(cards)
        picks, used = self.pick_round(source, number, list(state["used"]), random.Random(seed))
        new = dict(
            state, round=number, puzzles=picks, kinds={key: self.kind(source.get(key)) for key in picks},
            possible=self._possible(source, picks), used=used, scores=_zeros(), team=0, results=[],
            style_notice=state["style_notice"] if state["phase"] == CHOOSING else None,
            hearts_left=self._budget(state["style"]) if bet.is_bet_round(number) else None,
        )
        if new_game:
            new.update(totals=_zeros(), team_total=0, streaks=_zeros(), team_streak=0, round_scores=[])
        return self._begin(new, source, 0, now, present)

    def _begin(self, state, source, index, now, present):
        """Start an item, or wait on "Ready?" if someone isn't in the space."""
        if present is not None and index < len(state["puzzles"]) and not set(SLOTS) <= set(present):
            return self._waiting(state, index)
        return self._on_puzzle(state, source, index, now)

    @staticmethod
    def _budget(style):
        return {TEAM_KEY: bet.HEARTS} if style == ps.TEAM else {slot: bet.HEARTS for slot in SLOTS}

    @staticmethod
    def _betting(state):
        return state.get("hearts_left") is not None

    def _possible(self, source, keys):
        """Each item's full value, the final one doubled: for "on pace"."""
        return [ps.award(self.points(source.get(key)), final=ps.is_final(i, len(keys))) for i, key in enumerate(keys)]

    def _on_puzzle(self, state, source, index, now, deadline=None, look_until=None):
        new = dict(state, index=index, players=_players(), guesses=[], hint=None, outcome=None,
                   ready={slot: False for slot in SLOTS}, reveal_until=None, away=False,
                   team_hearts=0, team_hearts_by=None, look_until=None)
        if index >= len(state["puzzles"]):
            # What the round could have been worth too, for the game's stars (the bet
            # round's hearts on top).
            possible = sum(state["possible"]) + (bet.HEARTS if self._betting(state) else 0)
            scores = {"scores": state["scores"], "team": state["team"], "possible": possible}
            return dict(new, phase=ROUND_OVER, current=None, seconds=None, deadline=None,
                        round_scores=[*state["round_scores"], scores])
        card = source.get(state["puzzles"][index])
        if card is None:  # Removed since the round was picked: skip it.
            return self._on_puzzle(state, source, index + 1, now, deadline)
        seconds = self.seconds(card)
        current = {**self.public(card), "points": self.points(card)}
        if self._betting(state) and deadline is None:  # The look first; the timer after it.
            return dict(new, phase=BETTING, current=current, seconds=seconds, deadline=None,
                        look_until=look_until if look_until is not None else now + LOOK_MS)
        return dict(new, phase=GUESSING, current=current, seconds=seconds,
                    deadline=deadline if deadline is not None else now + seconds * 1000)

    @staticmethod
    def _timer(state, now):
        """The look is over: the item's timer starts now."""
        return dict(state, phase=GUESSING, look_until=None, deadline=now + state["seconds"] * 1000)

    def _bet(self, state, slot, cards, payload, now, present):
        if not state["current"] or payload.get("card") != state["current"]["key"]:
            raise ActionInvalid("That puzzle is over.")
        if now >= state["look_until"]:
            raise ActionInvalid("The timer has started: bets are closed.")
        team = state["style"] == ps.TEAM
        players = {key: dict(value) for key, value in state["players"].items()}
        if not team and players[slot]["bet"]:
            raise ActionInvalid("You've already picked.")
        left = state["hearts_left"][TEAM_KEY if team else slot]
        hearts = bet.validate_bet(payload.get("hearts"), left)
        players[slot]["bet"] = True
        new = dict(state, players=players)
        if team:
            new.update(team_hearts=hearts, team_hearts_by=slot)  # The last pick stands.
        else:
            players[slot]["hearts"] = hearts
        waiting_for = set(SLOTS) if present is None else set(present) | {slot}
        if all(players[s]["bet"] for s in waiting_for & set(SLOTS)):
            return self._timer(new, now)
        return new

    def _advance(self, state, cards, now, present=None):
        return self._begin(dict(state, style_notice=None), as_source(cards), state["index"] + 1, now, present)

    def _wait(self, state, cards, now):
        """The next item, on "Ready?" (nobody was online)."""
        if state["index"] + 1 >= len(state["puzzles"]):
            return self._advance(state, cards, now)  # The round is over: nothing to wait for.
        return self._waiting(dict(state, style_notice=None), state["index"] + 1)

    @staticmethod
    def _waiting(state, index):
        """An item on "Ready?": no emoji and no timer until it starts."""
        return dict(state, phase=READY, index=index, players=_players(), guesses=[], hint=None,
                    ready={slot: False for slot in SLOTS}, current=None, seconds=None, deadline=None,
                    reveal_until=None, away=False, team_hearts=0, team_hearts_by=None, look_until=None)

    def _final(self, state):
        return ps.is_final(state["index"], len(state["puzzles"]))

    def _play(self, state, action, slot, cards, payload, now):
        if not state["current"] or payload.get("card") != state["current"]["key"]:
            raise ActionInvalid("That puzzle is over.")
        if now >= state["deadline"]:
            raise ActionInvalid("Time's up.")
        card = as_source(cards).get(state["current"]["key"])
        if card is None:
            raise ActionInvalid("That puzzle is over.")
        team = state["style"] == ps.TEAM
        players = {key: dict(value) for key, value in state["players"].items()}
        me = players[slot]
        tries = self.tries[state["style"]]
        if not team and (me["place"] or me["gave_up"] or me["wrong"] >= tries):
            raise ActionInvalid("You're done with this puzzle.")
        if action == "hint":
            if (state["hint"] if team else me["hint"]) is not None:
                raise ActionInvalid("The hint is already out.")
            if team:
                return dict(state, hint={"by": slot, "text": card["hint"]})
            me["hint"] = card["hint"]
            return dict(state, players=players)
        if action == "give_up":
            if me["gave_up"]:
                raise ActionInvalid("You've already given up.")
            me["gave_up"] = True
            return self._maybe_over(dict(state, players=players), card, now)
        text = payload.get("text")
        if not isinstance(text, str) or len(text) > MAX_GUESS_CHARS:
            raise ActionInvalid("Type a guess (up to 100 characters).")
        result = self.check(card, text)
        if result is None:
            raise ActionInvalid("Type a guess (up to 100 characters).")
        if result == CLOSE and me["close"] >= ps.CLOSE_LIMIT:
            result = WRONG  # The fourth "close" is an ordinary wrong try.
        me["guessed"] += 1
        me["close"] += result == CLOSE
        me["wrong"] += result == WRONG
        guesses = [*state["guesses"], {"by": slot, "text": text.strip(), "result": result}]
        new = dict(state, players=players, guesses=guesses)
        if result == CORRECT:
            hinted = (state["hint"] is not None) if team else (me["hint"] is not None)
            place = 1 if team else 1 + sum(1 for p in players.values() if p["place"])
            points = ps.award(self.points(card), place=place, final=self._final(state),
                              hint_cost=self.hint_cost(state["round"]) if hinted else 0)
            me["place"], me["points"] = place, points
            if self._betting(state):
                pass  # With the hearts, at the item's end.
            elif team:
                new.update(team=state["team"] + points, team_total=state["team_total"] + points)
            else:
                new.update(scores=dict(state["scores"], **{slot: state["scores"][slot] + points}),
                           totals=dict(state["totals"], **{slot: state["totals"][slot] + points}))
        return self._maybe_over(new, card, now)

    def _maybe_over(self, state, card, now):
        players = state["players"].values()
        if state["style"] == ps.TEAM:
            tries = self.tries[ps.TEAM]
            done = (any(p["place"] for p in players) or sum(p["wrong"] for p in players) >= tries
                    or all(p["gave_up"] for p in players))
        else:
            tries = self.tries[ps.RACE]
            done = all(p["place"] or p["gave_up"] or p["wrong"] >= tries for p in players)
        return self._over(state, card, now, timed_out=False) if done else state

    def _over(self, state, card, now, timed_out):
        players = state["players"]
        solved = {slot: players[slot]["place"] is not None for slot in SLOTS}
        team = state["style"] == ps.TEAM
        new = dict(state)
        result = {"emoji": state["current"]["emoji"], "answer": card["answer"],
                  "points": {slot: players[slot]["points"] for slot in SLOTS},
                  "places": {slot: players[slot]["place"] for slot in SLOTS},
                  "team_points": sum(players[slot]["points"] for slot in SLOTS),
                  # For the scoreboard's badges (play_style.badges_earned); kept
                  # in the room's state only, never shown as such. Team up
                  # shares one hint.
                  "kind": self.kind(card), "final": self._final(state),
                  "hinted": {slot: (state["hint"] is not None) if team else (players[slot]["hint"] is not None)
                             for slot in SLOTS}}
        if self._betting(state):
            new.update(self._settle_bets(state, result, solved))
            result.update(hearts=new.pop("_hearts"), change=new.pop("_change"))
        return dict(
            new, phase=REVEAL, reveal_until=now + ps.REVEAL_MS, ready={slot: False for slot in SLOTS},
            outcome={"answer": card["answer"], "timed_out": timed_out},
            results=[*state["results"], result],
            streaks={slot: ps.streak_after(state["streaks"][slot], solved[slot]) for slot in SLOTS},
            team_streak=ps.streak_after(state["team_streak"], any(solved.values())),
        )

    @staticmethod
    def _settle_bets(state, result, solved):
        """The item's points and hearts, into the round's scores (never
        below 0); the hearts bet are spent."""
        left = dict(state["hearts_left"])
        if state["style"] == ps.TEAM:
            hearts = state["team_hearts"]
            change = bet.settle(any(solved.values()), result["team_points"], hearts, final=False)
            team = bet.floor_round(state["team"] + change)
            left[TEAM_KEY] -= hearts
            return {"team": team, "team_total": state["team_total"] + team - state["team"], "hearts_left": left,
                    "_hearts": {TEAM_KEY: hearts}, "_change": {TEAM_KEY: change}}
        hearts = {slot: state["players"][slot]["hearts"] for slot in SLOTS}
        # Points already carry the final double, the second place's half and the hint.
        change = {slot: bet.settle(solved[slot], result["points"][slot], hearts[slot], final=False)
                  for slot in SLOTS}
        scores = {slot: bet.floor_round(state["scores"][slot] + change[slot]) for slot in SLOTS}
        totals = {slot: state["totals"][slot] + scores[slot] - state["scores"][slot] for slot in SLOTS}
        for slot in SLOTS:
            left[slot] -= hearts[slot]
        return {"scores": scores, "totals": totals, "hearts_left": left, "_hearts": hearts, "_change": change}

    def settle(self, state, cards, now, present=None):
        """End an item whose time is up, or a reveal that has run its 3
        seconds, or a bet round's look. One step at a time: a reveal settled
        late still shows, and the next item gets its full time from now."""
        if state["phase"] == BETTING and now >= state["look_until"]:
            source = as_source(cards)
            if source.get(state["current"]["key"]) is None:  # Taken out of the bank: its bets go back.
                return self._on_puzzle(state, source, state["index"] + 1, now)
            if now - state["look_until"] > ps.AWAY_AFTER_MS:  # Nobody was there: wait on "Ready?".
                return self._waiting(state, state["index"])
            return self._timer(state, now)
        if state["phase"] == GUESSING and state["deadline"] is not None and now >= state["deadline"]:
            source = as_source(cards)
            card = source.get(state["current"]["key"])
            if card is None:
                return self._on_puzzle(state, source, state["index"] + 1, now)
            away = now - state["deadline"] > ps.AWAY_AFTER_MS
            return dict(self._over(state, card, now, timed_out=True), away=away)
        if state["phase"] == REVEAL and now >= state["reveal_until"]:
            if state["away"] or now - state["reveal_until"] > ps.AWAY_AFTER_MS:
                return self._wait(state, cards, now)
            return self._advance(state, cards, now, present)
        return state

    def view(self, state, viewer_slot):
        """What one player may see: never the answer before the reveal; in
        Race, never the other's guesses or hint."""
        mine, theirs = str(viewer_slot), str(3 - viewer_slot)
        team = state["style"] == ps.TEAM
        me, them = state["players"][mine], state["players"][theirs]
        final = self._final(state) if state["current"] else False
        view = {
            **ps.style_view(state, viewer_slot, self.default_style),
            "phase": state["phase"], "round": state["round"], "rounds": ps.ROUNDS_PER_GAME,
            "number": min(state["index"] + 1, len(state["puzzles"])), "total": len(state["puzzles"]),
            "current": state["current"], "seconds": state["seconds"], "deadline": state["deadline"],
            "reveal_until": state["reveal_until"], "final": final,
            "points": ps.award(state["current"]["points"], final=final) if state["current"] else None,
            "hint_cost": self.hint_cost(state["round"]),
            "ready": {"mine": state["ready"][mine], "partner": state["ready"][theirs]},
            "close_left": max(0, ps.CLOSE_LIMIT - me["close"]),
            "outcome": None, "results": None, "round_winner": None, "new_best": None,
            # For "on pace" (Team up's music): what this round's items so far, and all of
            # them, were worth at full value.
            "possible_so_far": sum(state["possible"][:len(state["results"])]),
            "round_possible": sum(state["possible"]),
            "game_over": state["phase"] == ROUND_OVER and state["round"] >= ps.ROUNDS_PER_GAME,
            "game_winner": None,
            # A round's end: its stars (and the game's, at its end), and any
            # badge or title it brought (play_style; marked by play.services).
            "stars": None, "news": None,
            # The bet round (play.games.bet).
            "bet_round": self._betting(state), "look_until": state.get("look_until"),
            "hearts_most": bet.MOST, "hearts_labels": {str(n): label for n, label in bet.LABELS.items()},
            "hearts_left": None, "my_hearts": None, "hearts_by": None, "my_bet": None, "partner_bet": None,
        }
        if self._betting(state):
            if team:  # One shared bet: both see it, and who set it.
                view.update(hearts_left=state["hearts_left"][TEAM_KEY], my_hearts=state["team_hearts"],
                            hearts_by=ps.relative(state.get("team_hearts_by"), viewer_slot),
                            my_bet=me["bet"], partner_bet=them["bet"])
            else:  # Your own; of the other's, only whether they've picked.
                view.update(hearts_left=state["hearts_left"][mine], my_hearts=me["hearts"], my_bet=me["bet"],
                            partner_bet=them["bet"])
        who = lambda slot: ps.relative(slot, viewer_slot)  # noqa: E731
        # Each finished round's score, for the game's end.
        view["rounds_played"] = [
            {"team": r["team"]} if team else {"mine": r["scores"][mine], "partner": r["scores"][theirs]}
            for r in state["round_scores"]]
        if team:
            view.update(
                team_score=state["team"], team_total=state["team_total"], streak=state["team_streak"],
                on_fire=ps.on_fire(state["team_streak"]),
                guesses=[{"by": who(g["by"]), "text": g["text"], "result": g["result"]} for g in state["guesses"]],
                tries_left=max(0, self.tries[ps.TEAM] - sum(p["wrong"] for p in state["players"].values())),
                hint=state["hint"]["text"] if state["hint"] else None,
                hinted_by=who(state["hint"]["by"]) if state["hint"] else None,
                gave_up=me["gave_up"], partner_gave_up=them["gave_up"],
            )
        else:
            tries = self.tries[ps.RACE]
            view.update(
                my_score=state["scores"][mine], partner_score=state["scores"][theirs],
                totals={"mine": state["totals"][mine], "partner": state["totals"][theirs]},
                streak=state["streaks"][mine], partner_streak=state["streaks"][theirs],
                on_fire=ps.on_fire(state["streaks"][mine]), partner_on_fire=ps.on_fire(state["streaks"][theirs]),
                guesses=[{"text": g["text"], "result": g["result"]} for g in state["guesses"] if g["by"] == mine],
                tries_left=max(0, tries - me["wrong"]), gave_up=me["gave_up"], solved=me["place"], hint=me["hint"],
                partner={"guessed": them["guessed"], "hinted": them["hint"] is not None,
                         "solved": them["place"] is not None,
                         "out": them["place"] is None and (them["gave_up"] or them["wrong"] >= tries),
                         "tries_left": max(0, tries - them["wrong"])},
            )
        if state["phase"] == REVEAL and state["outcome"]:
            last = state["results"][-1]
            outcome = {"answer": state["outcome"]["answer"], "timed_out": state["outcome"]["timed_out"]}
            if team:
                solver = next((slot for slot in SLOTS if last["places"][slot]), None)
                outcome.update(team_points=last["team_points"], solved_by=who(solver))
                if "hearts" in last:
                    outcome.update(team_hearts=last["hearts"][TEAM_KEY], team_change=last["change"][TEAM_KEY])
            else:
                outcome.update(
                    my_points=last["points"][mine], partner_points=last["points"][theirs],
                    solved=[{"who": who(slot), "place": last["places"][slot]}
                            for slot in sorted((s for s in SLOTS if last["places"][s]),
                                               key=lambda s: last["places"][s])])
                if "hearts" in last:  # Both bets, now that it's over.
                    outcome.update(my_hearts=last["hearts"][mine], partner_hearts=last["hearts"][theirs],
                                   my_change=last["change"][mine], partner_change=last["change"][theirs])
            view["outcome"] = outcome
        if state["phase"] == READY and state["results"]:
            last = state["results"][-1]
            view["previous"] = {"emoji": last["emoji"], "answer": last["answer"]}
        if state["phase"] == ROUND_OVER:
            view["results"] = [
                {"emoji": r["emoji"], "answer": r["answer"],
                 **({"team_points": r["team_points"]} if team else
                    {"my_points": r["points"][mine], "partner_points": r["points"][theirs]})}
                for r in state["results"]]
            rounds = state["round_scores"]
            last = rounds[-1] if rounds else {}
            mine_or_team = (lambda r: r["team"]) if team else (lambda r: r["scores"][mine])  # noqa: E731
            game_stars = None
            if view["game_over"] and rounds and all("possible" in r for r in rounds):
                game_stars = ps.stars(sum(mine_or_team(r) for r in rounds), sum(r["possible"] for r in rounds))
            view["stars"] = {"round": ps.stars(mine_or_team(last), last.get("possible", sum(state["possible"])))
                             if last else 0, "game": game_stars}
            if last.get("new_badges") or last.get("new_title"):
                view["news"] = {"badges": [ps.BADGE_NAMES[key] for key in last.get("new_badges", [])],
                                "title": last.get("new_title")}
            if team:
                view["new_best"] = bool(state["round_scores"] and state["round_scores"][-1].get("new_best"))
            else:
                view["round_winner"] = who(ps.leader(state["scores"])) or "tie"
                if view["game_over"]:
                    view["game_winner"] = who(ps.leader(state["totals"])) or "tie"
        return view

    @staticmethod
    def forget_answers(state):
        """Typed guesses go (switching games, the space closing); counts,
        hints asked for and scores stay."""
        return dict(state, guesses=[])

    def insert_card(self, state, card, seed):
        return state  # Custom questions never join these games.

    def refit(self, state, cards, seed, added=()):
        """"Keep it sweet" changed: items no longer allowed leave the rest
        of the round (unused ones of the same kind take their place), and
        the one on screen is replaced at once, keeping its time."""
        source = as_source(cards)
        allowed = {card["key"] for card in source.all()}
        rng = random.Random(seed)
        puzzles, used, kinds = list(state["puzzles"]), list(state["used"]), dict(state["kinds"])
        on_screen = state["phase"] in (GUESSING, BETTING)
        upcoming = range(state["index"] + (0 if on_screen else 1), len(puzzles))
        for position in upcoming:
            key = puzzles[position]
            if key in allowed:
                continue
            spare = sorted(k for k in allowed if k not in used and k not in puzzles)
            same = [k for k in spare if self.kind(source.get(k)) == kinds.get(key)] or spare
            rng.shuffle(same)
            if same:
                puzzles[position] = same[0]
                used.append(same[0])
                kinds[same[0]] = self.kind(source.get(same[0]))
            else:
                puzzles[position] = None
        kept = [key for key in puzzles if key is not None]
        new = dict(state, puzzles=kept, used=used, kinds=kinds, possible=self._possible(source, kept))
        if on_screen and state["current"] and state["current"]["key"] not in allowed:
            if state["phase"] == BETTING:  # A fresh look at the new one, ending when the old one's would; bets go back.
                return self._on_puzzle(new, source, state["index"], now=None, look_until=state["look_until"])
            return self._on_puzzle(new, source, state["index"], now=None, deadline=state["deadline"])
        return new
