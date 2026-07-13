import io
import random

import pytest

native = pytest.importorskip("itchlob._native")

from itchlob.itch_parser import iter_messages
from itchlob.matching_engine import MatchingEngine, Order, OrderType, Side
from itchlob.order_book import OrderBook
from itchlob.synthetic import make_feed

SIDES = {Side.BUY: native.Side.BUY, Side.SELL: native.Side.SELL}
TYPES = {
    OrderType.LIMIT: native.OrderType.LIMIT,
    OrderType.MARKET: native.OrderType.MARKET,
    OrderType.IOC: native.OrderType.IOC,
    OrderType.FOK: native.OrderType.FOK,
}


def random_order(rng: random.Random, order_id: int) -> Order:
    side = Side.BUY if rng.random() < 0.5 else Side.SELL
    price = 150_0000 + rng.randint(-40, 40) * 100
    quantity = rng.randint(1, 10) * 100
    roll = rng.random()
    if roll < 0.80:
        otype = OrderType.LIMIT
    elif roll < 0.90:
        otype = OrderType.IOC
    elif roll < 0.95:
        otype = OrderType.MARKET
    else:
        otype = OrderType.FOK
    return Order(order_id, side, price, quantity, otype)


def test_engine_parity_on_random_stream():
    rng = random.Random(42)
    py = MatchingEngine()
    cpp = native.Engine(min_price=140_0000, max_price=160_0000, tick=100)
    resting: list[int] = []

    for order_id in range(1, 20_001):
        if rng.random() < 0.75 or not resting:
            order = random_order(rng, order_id)
            py_fills = py.submit(order)
            cpp_fills = cpp.submit(order_id, SIDES[order.side], order.price,
                                   order.quantity, TYPES[order.order_type])
            assert cpp_fills == len(py_fills)
            if order.order_type is OrderType.LIMIT:
                resting.append(order_id)
        else:
            victim = resting.pop(rng.randrange(len(resting)))
            assert py.cancel(victim) == cpp.cancel(victim)
        assert cpp.best_bid() == py.best_bid()
        assert cpp.best_ask() == py.best_ask()

    py_fills = [(f.taker_id, f.maker_id, f.price, f.quantity, f.seq)
                for f in py.fills]
    assert cpp.fills() == py_fills
    assert len(py_fills) > 1000  # the stream actually exercised matching


def test_book_parity_on_synthetic_feed():
    feed = make_feed(30_000, seed=13)
    py = OrderBook("AAPL")
    for msg in iter_messages(io.BytesIO(feed)):
        py.apply(msg)
    cpp = native.Book("AAPL")
    cpp.apply(feed)

    assert cpp.best_bid() == py.best_bid()
    assert cpp.best_ask() == py.best_ask()
    assert cpp.spread() == py.spread()
    assert cpp.executed_volume == py.executed_volume
    assert cpp.open_orders() == py.open_orders()
    py_depth, cpp_depth = py.depth(10), cpp.depth(10)
    assert cpp_depth["bids"] == py_depth["bids"]
    assert cpp_depth["asks"] == py_depth["asks"]
    assert py.open_orders() > 0


def test_native_book_rejects_truncated_buffer():
    feed = make_feed(100)
    book = native.Book("AAPL")
    with pytest.raises(ValueError):
        book.apply(feed[:-1])


def test_native_engine_rejects_off_ladder_price():
    eng = native.Engine(min_price=100, max_price=200, tick=10)
    with pytest.raises(IndexError):
        eng.submit(1, native.Side.BUY, 300, 10, native.OrderType.LIMIT)
    with pytest.raises(IndexError):
        eng.submit(1, native.Side.BUY, 105, 10, native.OrderType.LIMIT)


def test_native_level_volume():
    eng = native.Engine(min_price=100, max_price=200, tick=10)
    eng.submit(1, native.Side.SELL, 150, 30, native.OrderType.LIMIT)
    eng.submit(2, native.Side.SELL, 150, 20, native.OrderType.LIMIT)
    assert eng.level_volume(native.Side.SELL, 150) == 50
    eng.cancel(1)
    assert eng.level_volume(native.Side.SELL, 150) == 20
