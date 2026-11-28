"""Who a bank question is for (owner, 2026-11-27): friends spaces get only
the questions marked friends_ok; everything else is for couples only. The
owner's classification of the 1,738 Sweet questions is
data/friends_audience.tsv (game migration 0014); a new question is
couple-only until someone marks it, and every Spicy question is couple-only
by rule."""

COUPLE_ONLY, FRIENDS_OK = "couple_only", "friends_ok"
AUDIENCES = [(COUPLE_ONLY, "Couples only"), (FRIENDS_OK, "Friends too")]
