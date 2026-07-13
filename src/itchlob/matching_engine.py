# Price-time priority matching engine. This is the order-entry side of the
# system: it decides what trades, unlike the order book, which replays what
# an exchange already decided. LIMIT, MARKET, IOC, and FOK order types,
# partial fills, O(1) cancels (lazy removal from level queues).

from __future__ import annotations

import heapq
from collections import deque
from dataclasses import dataclass, field
from enum import Enum


class Side(Enum):
    BUY = "B"
    SELL = "S"


class OrderType(Enum):
    LIMIT = "limit"
    MARKET = "market"
    IOC = "ioc"
    FOK = "fok"


@dataclass(slots=True)
class Order:
    order_id: int
    side: Side
    price: int
    quantity: int
    order_type: OrderType = OrderType.LIMIT
    remaining: int = field(init=False)

    def __post_init__(self) -> None:
        self.remaining = self.quantity


@dataclass(frozen=True, slots=True)
class Fill:
    taker_id: int
    maker_id: int
    price: int
    quantity: int
    seq: int


class _BookSide:
    # price -> FIFO queue of resting orders, with a lazily-cleaned heap of
    # candidate best prices (negated for bids so the heap min is the best).
    __slots__ = ("levels", "heap", "sign")

    def __init__(self, sign: int) -> None:
        self.levels: dict[int, deque[Order]] = {}
        self.heap: list[int] = []
        self.sign = sign

    def rest(self, order: Order) -> None:
        level = self.levels.get(order.price)
        if level is None:
            self.levels[order.price] = deque((order,))
            heapq.heappush(self.heap, self.sign * order.price)
        else:
            level.append(order)

    def prune(self) -> None:
        # Drop cancelled orders and dead levels from the front so the best
        # price is truthful.
        while self.heap:
            price = self.sign * self.heap[0]
            level = self.levels.get(price)
            if level is None:
                heapq.heappop(self.heap)
                continue
            while level and level[0].remaining == 0:
                level.popleft()
            if level:
                return
            del self.levels[price]
            heapq.heappop(self.heap)

    def best_price(self) -> int | None:
        self.prune()
        return self.sign * self.heap[0] if self.heap else None

    def crossing_prices(self, taker: Order) -> list[int]:
        prices = sorted(self.sign * p for p in self.levels)
        return [self.sign * key for key in prices
                if _crosses(taker, self.sign * key)]


def _crosses(taker: Order, maker_price: int) -> bool:
    if taker.order_type is OrderType.MARKET:
        return True
    if taker.side is Side.BUY:
        return taker.price >= maker_price
    return taker.price <= maker_price


class MatchingEngine:
    def __init__(self) -> None:
        self._bids = _BookSide(-1)
        self._asks = _BookSide(1)
        self._by_id: dict[int, Order] = {}
        self._seq = 0
        self.fills: list[Fill] = []

    def submit(self, order: Order) -> list[Fill]:
        if order.order_type is OrderType.FOK and not self._can_fill(order):
            return []
        fills = self._match(order)
        if order.remaining > 0 and order.order_type is OrderType.LIMIT:
            self._rest(order)
        return fills

    def cancel(self, order_id: int) -> bool:
        order = self._by_id.pop(order_id, None)
        if order is None:
            return False
        order.remaining = 0
        return True

    def best_bid(self) -> int | None:
        return self._bids.best_price()

    def best_ask(self) -> int | None:
        return self._asks.best_price()

    def _contra(self, side: Side) -> _BookSide:
        return self._asks if side is Side.BUY else self._bids

    def _rest(self, order: Order) -> None:
        side = self._bids if order.side is Side.BUY else self._asks
        side.rest(order)
        self._by_id[order.order_id] = order

    def _match(self, taker: Order) -> list[Fill]:
        out: list[Fill] = []
        contra = self._contra(taker.side)
        while taker.remaining > 0:
            contra.prune()
            price = contra.sign * contra.heap[0] if contra.heap else None
            if price is None or not _crosses(taker, price):
                break
            level = contra.levels[price]
            while level and taker.remaining > 0:
                maker = level[0]
                if maker.remaining == 0:
                    level.popleft()
                    continue
                qty = min(taker.remaining, maker.remaining)
                taker.remaining -= qty
                maker.remaining -= qty
                self._seq += 1
                fill = Fill(taker.order_id, maker.order_id, price, qty,
                            self._seq)
                out.append(fill)
                self.fills.append(fill)
                if maker.remaining == 0:
                    level.popleft()
                    self._by_id.pop(maker.order_id, None)
        return out

    def _can_fill(self, taker: Order) -> bool:
        needed = taker.quantity
        contra = self._contra(taker.side)
        for price in contra.crossing_prices(taker):
            needed -= sum(o.remaining for o in contra.levels[price])
            if needed <= 0:
                return True
        return False
