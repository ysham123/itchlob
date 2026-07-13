# L3 order book reconstruction for a single instrument, driven by an ITCH
# event stream. Per-order state plus aggregated price levels. This is the
# correctness reference the C++ core is checked against.

from __future__ import annotations

import heapq
from dataclasses import dataclass

from .itch_parser import (
    AddOrder, ItchMessage, OrderCancel, OrderDelete, OrderExecuted,
    OrderExecutedWithPrice, OrderReplace,
)


@dataclass(slots=True)
class _Order:
    side: str
    price: int
    shares: int


class _Side:
    # Aggregated shares per price. The heap holds candidate best prices
    # (negated for bids) and is cleaned lazily: entries whose price no
    # longer has a live level are discarded when they surface.
    __slots__ = ("levels", "heap", "sign")

    def __init__(self, sign: int) -> None:
        self.levels: dict[int, int] = {}
        self.heap: list[int] = []
        self.sign = sign

    def add(self, price: int, shares: int) -> None:
        if price in self.levels:
            self.levels[price] += shares
        else:
            self.levels[price] = shares
            heapq.heappush(self.heap, self.sign * price)

    def remove(self, price: int, shares: int) -> None:
        remaining = self.levels.get(price, 0) - shares
        if remaining > 0:
            self.levels[price] = remaining
        else:
            self.levels.pop(price, None)

    def best(self) -> tuple[int, int] | None:
        while self.heap:
            price = self.sign * self.heap[0]
            shares = self.levels.get(price)
            if shares is not None:
                return price, shares
            heapq.heappop(self.heap)
        return None

    def top(self, n: int) -> list[tuple[int, int]]:
        prices = heapq.nsmallest(n, (self.sign * p for p in self.levels))
        return [(self.sign * key, self.levels[self.sign * key])
                for key in prices]


class OrderBook:
    def __init__(self, stock: str) -> None:
        self.stock = stock
        self.executed_volume = 0
        self._orders: dict[int, _Order] = {}
        self._bids = _Side(-1)
        self._asks = _Side(1)

    def apply(self, msg: ItchMessage) -> None:
        if isinstance(msg, AddOrder):
            if msg.stock != self.stock:
                return
            self._orders[msg.order_ref] = _Order(msg.side, msg.price,
                                                 msg.shares)
            self._side(msg.side).add(msg.price, msg.shares)
        elif isinstance(msg, OrderExecuted):
            self._reduce(msg.order_ref, msg.shares, printed=True)
        elif isinstance(msg, OrderExecutedWithPrice):
            # Non-printable executions adjust the book but are not trades
            # for volume purposes (they re-print elsewhere, e.g. crosses).
            self._reduce(msg.order_ref, msg.shares,
                         printed=msg.printable == "Y")
        elif isinstance(msg, OrderCancel):
            self._reduce(msg.order_ref, msg.shares, printed=False)
        elif isinstance(msg, OrderDelete):
            order = self._orders.pop(msg.order_ref, None)
            if order is not None:
                self._side(order.side).remove(order.price, order.shares)
        elif isinstance(msg, OrderReplace):
            order = self._orders.pop(msg.old_order_ref, None)
            if order is not None:
                self._side(order.side).remove(order.price, order.shares)
                self._orders[msg.new_order_ref] = _Order(
                    order.side, msg.price, msg.shares)
                self._side(order.side).add(msg.price, msg.shares)

    def best_bid(self) -> tuple[int, int] | None:
        return self._bids.best()

    def best_ask(self) -> tuple[int, int] | None:
        return self._asks.best()

    def spread(self) -> int | None:
        bid, ask = self._bids.best(), self._asks.best()
        if bid is None or ask is None:
            return None
        return ask[0] - bid[0]

    def depth(self, n: int = 5) -> dict[str, list[tuple[int, int]]]:
        return {"bids": self._bids.top(n), "asks": self._asks.top(n)}

    def open_orders(self) -> int:
        return len(self._orders)

    def _side(self, side: str) -> _Side:
        return self._bids if side == "B" else self._asks

    def _reduce(self, ref: int, shares: int, *, printed: bool) -> None:
        order = self._orders.get(ref)
        if order is None:
            return
        taken = min(shares, order.shares)
        order.shares -= taken
        self._side(order.side).remove(order.price, taken)
        if printed:
            self.executed_volume += taken
        if order.shares == 0:
            del self._orders[ref]
