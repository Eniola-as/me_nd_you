"""Where visitors came from: a page opened with ?ref=<source> counts a visit
under that source. The source travels on to sign-up only in links and a
hidden form field (?from=<source>), never in a cookie or session, so a
sign-up is counted under it only if it happens in that same visit."""

SOURCES = ("tiktok", "instagram", "whatsapp", "x", "card")
OTHER = "other"
VISIT_PARAM = "ref"  # Counted as a visit.
CARRY_PARAM = "from"  # Carried on from a counted visit; not counted again.


def normalize(value):
    """One of SOURCES, or OTHER for anything else."""
    value = (value or "").strip().lower()
    return value if value in SOURCES else OTHER


def carried(request):
    """The source this page should pass on to sign-up, or None."""
    for param in (VISIT_PARAM, CARRY_PARAM):
        if param in request.GET:
            return normalize(request.GET[param])
    return None
