"""Small server-drawn SVG charts for the Insights page: no JavaScript, no
library (docs/INSIGHTS_PLAN.md §5)."""

from django import template
from django.utils.html import escape
from django.utils.safestring import mark_safe

register = template.Library()

WIDTH, HEIGHT, TOP = 300, 90, 14  # TOP leaves room for the largest value.


@register.simple_tag
def bar_chart(points, label):
    """One bar per day; a day filled in by the backfill is drawn fainter.
    Each bar's <title> gives its date and value, the latest value is
    written on the chart, and a folded "See numbers" table lists them all."""
    peak = max((p["value"] for p in points), default=0) or 1
    step = WIDTH / max(len(points), 1)
    bars = []
    for i, point in enumerate(points):
        height = (HEIGHT - TOP) * point["value"] / peak
        css = ' class="backfilled"' if point["backfilled"] else ""
        bars.append(
            f'<rect{css} x="{i * step + 1:.1f}" y="{HEIGHT - height:.1f}" width="{max(step - 2, 1):.1f}" '
            f'height="{height:.1f}"><title>{point["date"].isoformat()}: {point["value"]}</title></rect>'
        )
    first = points[0]["date"].isoformat() if points else ""
    last = points[-1]["date"].isoformat() if points else ""
    latest = ""
    if points:
        top = HEIGHT - (HEIGHT - TOP) * points[-1]["value"] / peak
        latest = (f'<text class="latest" x="{WIDTH}" y="{min(max(top - 3, 10), HEIGHT - 2):.1f}" '
                  f'text-anchor="end">{points[-1]["value"]}</text>')
    rows = "".join(
        f'<tr><td>{p["date"].isoformat()}{" (may undercount)" if p["backfilled"] else ""}</td>'
        f'<td>{p["value"]}</td></tr>'
        for p in points
    )
    return mark_safe(
        f'<svg class="chart" viewBox="0 0 {WIDTH} {HEIGHT + 14}" role="img" aria-label="{escape(label)}">'
        f'<text x="0" y="10">max {max((p["value"] for p in points), default=0)}</text>'
        + "".join(bars) + latest
        + f'<text x="0" y="{HEIGHT + 12}">{first}</text>'
        f'<text x="{WIDTH}" y="{HEIGHT + 12}" text-anchor="end">{last}</text></svg>'
        # Phones can't hover: every value, folded away under the chart.
        f'<details><summary>See numbers</summary><div class="table-scroll"><table>'
        f'<tr><th>Date</th><th>Value</th></tr>{rows}</table></div></details>'
    )
