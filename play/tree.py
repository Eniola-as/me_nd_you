"""The space's tree (2026-12-24): one leaf for every day both answered the
Daily Question, a flower for every tenth. It only ever grows: a quiet week
changes nothing, and nothing about it is pushed or compared with anyone.
Drawn from the count alone, so there's nothing extra to store."""

import math

SHOWN = 120  # Leaves drawn; the count goes on.
GOLDEN = math.pi * (3 - math.sqrt(5))
WIDTH, HEIGHT = 220, 200


def tree(count):
    """What the page draws: the trunk, the leaves and the flowers."""
    size = min(1.0, 0.35 + math.sqrt(count) / 11)  # From a seedling to full size.
    top = HEIGHT - 26 - 92 * size
    radius = 16 + 62 * size
    leaves, flowers = [], []
    for n in range(min(count, SHOWN)):
        turn, reach = n * GOLDEN, radius * math.sqrt((n + 0.6) / max(min(count, SHOWN), 6))
        x, y = WIDTH / 2 + math.cos(turn) * reach * 1.12, top + math.sin(turn) * reach * 0.72
        spot = {"x": round(x, 1), "y": round(y, 1), "turn": round(math.degrees(turn) % 360), "tone": n % 3}
        (flowers if n % 10 == 9 else leaves).append(spot)
    line = ("Answer the Daily Question together and your first leaf grows." if not count
            else f"{count} {'leaf' if count == 1 else 'leaves'}, one for each day you both answered.")
    return {"leaves": leaves, "flowers": flowers, "trunk_top": round(top, 1), "base": HEIGHT - 14,
            "width": WIDTH, "height": HEIGHT, "thick": round(3 + 9 * size, 1), "count": count, "line": line}
