# Spec-conformant synthetic ITCH feed: a plausible mix of adds, executions,
# cancels, replaces, and deletes around a mid price. Used by the tests and
# the benchmark harness so neither depends on a multi-gigabyte sample file.
# Bids stay below mid and asks above it: an exchange output feed never
# shows a crossed book.

from __future__ import annotations

import random

from .itch_parser import (
    encode_add, encode_cancel, encode_delete, encode_execute,
    encode_execute_with_price, encode_replace,
)


def make_feed(n: int, stock: str = "AAPL", seed: int = 7,
              mid: int = 150_0000) -> bytes:
    rng = random.Random(seed)
    out = bytearray()
    live: list[int] = []
    state: dict[int, tuple[str, int]] = {}  # ref -> (side, shares left)
    next_ref = 0

    def price_for(side: str) -> int:
        offset = rng.randint(1, 50) * 100
        return mid - offset if side == "B" else mid + offset

    for i in range(n):
        roll = rng.random()
        if roll < 0.50 or not live:
            next_ref += 1
            side = "B" if rng.random() < 0.5 else "S"
            qty = rng.randint(1, 10) * 100
            symbol = stock if rng.random() < 0.95 else "MSFT"
            out += encode_add(i, next_ref, side, qty, symbol,
                              price_for(side))
            if symbol == stock:
                live.append(next_ref)
                state[next_ref] = (side, qty)
            continue

        j = rng.randrange(len(live))
        ref = live[j]
        side, left = state[ref]
        if roll < 0.68:
            take = min(100, left)
            out += encode_execute(i, ref, take, i)
        elif roll < 0.74:
            take = min(100, left)
            printable = "Y" if roll < 0.71 else "N"
            out += encode_execute_with_price(i, ref, take, i, printable, mid)
        elif roll < 0.86:
            take = min(100, left)
            out += encode_cancel(i, ref, take)
        elif roll < 0.94:
            next_ref += 1
            qty = rng.randint(1, 10) * 100
            out += encode_replace(i, ref, next_ref, qty, price_for(side))
            live[j] = next_ref
            del state[ref]
            state[next_ref] = (side, qty)
            continue
        else:
            out += encode_delete(i, ref)
            live[j] = live[-1]
            live.pop()
            del state[ref]
            continue

        left -= take
        if left > 0:
            state[ref] = (side, left)
        else:
            live[j] = live[-1]
            live.pop()
            del state[ref]

    return bytes(out)
