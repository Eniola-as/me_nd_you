"""How much one connection, and one person, may ask of the game and chat
sockets (owner, 2026-12-24). Far above what anyone can tap or type, and
there so one broken or hostile page can't slow everyone else down.

In this one process's memory, like presence (docs/DEPLOYMENT.md)."""

import time

PER_SECOND = 8
BURST = 40
# Refused this many times in a row: the connection is closed.
PATIENCE = 200
SOCKETS_PER_PERSON = 24  # Each open page uses one or two.
CLOSE_CODE = 4429

_open = {}


class Allowance:
    """Refills at PER_SECOND, up to BURST at once."""

    def __init__(self, clock=time.monotonic):
        self.clock, self.left, self.at, self.refused = clock, float(BURST), clock(), 0

    def take(self):
        now = self.clock()
        self.left, self.at = min(BURST, self.left + (now - self.at) * PER_SECOND), now
        if self.left < 1:
            self.refused += 1
            return False
        self.left, self.refused = self.left - 1, 0
        return True

    @property
    def spent(self):
        return self.refused >= PATIENCE


def opened(user_id):
    """Count one more socket for this person; False if that's too many."""
    if _open.get(user_id, 0) >= SOCKETS_PER_PERSON:
        return False
    _open[user_id] = _open.get(user_id, 0) + 1
    return True


def closed(user_id):
    left = _open.get(user_id, 0) - 1
    if left > 0:
        _open[user_id] = left
    else:
        _open.pop(user_id, None)


def reset():
    """Forget everything (tests)."""
    _open.clear()
