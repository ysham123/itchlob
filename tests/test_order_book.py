import io

from itchlob.itch_parser import (
    encode_add, encode_cancel, encode_delete, encode_execute,
    encode_execute_with_price, encode_replace, iter_messages,
)
from itchlob.order_book import OrderBook


def replay(raw: bytes, stock: str = "AAPL") -> OrderBook:
    book = OrderBook(stock)
    for msg in iter_messages(io.BytesIO(raw)):
        book.apply(msg)
    return book


def test_lifecycle():
    book = replay(
        encode_add(1, 10, "B", 100, "AAPL", 150_0000)
        + encode_add(2, 11, "B", 50, "AAPL", 149_9000)
        + encode_add(3, 20, "S", 80, "AAPL", 150_1000)
        + encode_execute(4, 10, 30, 1)              # 70 left on best bid
        + encode_cancel(5, 10, 20)                  # 50 left
        + encode_replace(6, 20, 21, 60, 150_2000)   # ask moves up
        + encode_delete(7, 11))
    assert book.best_bid() == (150_0000, 50)
    assert book.best_ask() == (150_2000, 60)
    assert book.spread() == 2000
    assert book.executed_volume == 30
    assert book.open_orders() == 2


def test_level_aggregation_and_depth():
    book = replay(
        encode_add(1, 1, "B", 100, "AAPL", 150_0000)
        + encode_add(2, 2, "B", 200, "AAPL", 150_0000)
        + encode_add(3, 3, "B", 50, "AAPL", 149_8000)
        + encode_add(4, 4, "S", 70, "AAPL", 150_1000)
        + encode_add(5, 5, "S", 30, "AAPL", 150_3000))
    assert book.best_bid() == (150_0000, 300)
    assert book.depth(2) == {
        "bids": [(150_0000, 300), (149_8000, 50)],
        "asks": [(150_1000, 70), (150_3000, 30)],
    }


def test_ignores_other_symbols():
    book = replay(encode_add(1, 1, "B", 10, "MSFT", 100_0000))
    assert book.best_bid() is None
    assert book.open_orders() == 0


def test_full_execution_removes_order():
    book = replay(
        encode_add(1, 1, "S", 40, "AAPL", 150_0000)
        + encode_execute(2, 1, 40, 1))
    assert book.best_ask() is None
    assert book.open_orders() == 0
    assert book.executed_volume == 40


def test_nonprintable_execution_excluded_from_volume():
    book = replay(
        encode_add(1, 1, "S", 100, "AAPL", 150_0000)
        + encode_execute_with_price(2, 1, 30, 1, "N", 149_0000)
        + encode_execute_with_price(3, 1, 20, 2, "Y", 149_0000))
    assert book.best_ask() == (150_0000, 50)
    assert book.executed_volume == 20


def test_events_for_unknown_refs_ignored():
    book = replay(
        encode_execute(1, 99, 10, 1)
        + encode_cancel(2, 99, 10)
        + encode_delete(3, 99)
        + encode_replace(4, 99, 100, 10, 150_0000))
    assert book.open_orders() == 0
    assert book.executed_volume == 0


def test_best_bid_recovers_after_level_removed():
    book = replay(
        encode_add(1, 1, "B", 10, "AAPL", 150_0000)
        + encode_add(2, 2, "B", 20, "AAPL", 149_0000)
        + encode_delete(3, 1))
    assert book.best_bid() == (149_0000, 20)
    book.apply(next(iter_messages(
        io.BytesIO(encode_add(4, 3, "B", 5, "AAPL", 150_0000)))))
    assert book.best_bid() == (150_0000, 5)
