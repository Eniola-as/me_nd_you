"""Who a bank question is for (owner, 2026-11-27): friends spaces get only
the questions marked friends_ok; everything else is for couples only. The
owner's classification of the 1,738 Sweet questions is
data/friends_audience.tsv (game migration 0014); a new question is
couple-only until someone marks it, and every Spicy question is couple-only
by rule (a database constraint since game 0017).

friends_only (owner, 2026-12-02): questions about the friendship itself,
for friends spaces and never couples."""

COUPLE_ONLY, FRIENDS_OK, FRIENDS_ONLY = "couple_only", "friends_ok", "friends_only"
AUDIENCES = [(COUPLE_ONLY, "Couples only"), (FRIENDS_OK, "Friends too"), (FRIENDS_ONLY, "Friends only")]
FOR_COUPLES = (COUPLE_ONLY, FRIENDS_OK)
FOR_FRIENDS = (FRIENDS_OK, FRIENDS_ONLY)


def for_space(friends):
    """The audiences a space may be given: a friends space, or a couple space."""
    return FOR_FRIENDS if friends else FOR_COUPLES
