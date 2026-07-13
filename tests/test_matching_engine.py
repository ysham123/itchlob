from itchlob.matching_engine import MatchingEngine, Order, OrderType, Side


def fills(fs):
    return [(f.taker_id, f.maker_id, f.price, f.quantity) for f in fs]


def test_price_time_priority():
    eng = MatchingEngine()
    eng.submit(Order(1, Side.SELL, 101, 50))
    eng.submit(Order(2, Side.SELL, 101, 50))   # same price, later in time
    eng.submit(Order(3, Side.SELL, 100, 50))   # better price
    got = eng.submit(Order(4, Side.BUY, 101, 120))
    assert fills(got) == [(4, 3, 100, 50), (4, 1, 101, 50), (4, 2, 101, 20)]
    assert eng.best_ask() == 101               # order 2 has 30 left


def test_partial_fill_rests_remainder():
    eng = MatchingEngine()
    eng.submit(Order(1, Side.SELL, 100, 30))
    got = eng.submit(Order(2, Side.BUY, 100, 100))
    assert fills(got) == [(2, 1, 100, 30)]
    assert eng.best_bid() == 100               # 70 rests as a bid
    assert eng.best_ask() is None


def test_no_cross_no_fill():
    eng = MatchingEngine()
    eng.submit(Order(1, Side.SELL, 105, 50))
    got = eng.submit(Order(2, Side.BUY, 100, 50))
    assert got == []
    assert (eng.best_bid(), eng.best_ask()) == (100, 105)


def test_market_order_sweeps_levels():
    eng = MatchingEngine()
    eng.submit(Order(1, Side.SELL, 100, 10))
    eng.submit(Order(2, Side.SELL, 101, 10))
    got = eng.submit(Order(3, Side.BUY, 0, 15, OrderType.MARKET))
    assert fills(got) == [(3, 1, 100, 10), (3, 2, 101, 5)]


def test_market_order_on_empty_book_does_nothing():
    eng = MatchingEngine()
    assert eng.submit(Order(1, Side.BUY, 0, 10, OrderType.MARKET)) == []
    assert eng.best_bid() is None


def test_ioc_cancels_remainder():
    eng = MatchingEngine()
    eng.submit(Order(1, Side.SELL, 100, 10))
    got = eng.submit(Order(2, Side.BUY, 100, 50, OrderType.IOC))
    assert fills(got) == [(2, 1, 100, 10)]
    assert eng.best_bid() is None              # remainder did not rest


def test_fok_all_or_nothing():
    eng = MatchingEngine()
    eng.submit(Order(1, Side.SELL, 100, 10))
    assert eng.submit(Order(2, Side.BUY, 100, 50, OrderType.FOK)) == []
    assert eng.best_ask() == 100               # book untouched by the kill
    eng.submit(Order(3, Side.SELL, 101, 40))
    got = eng.submit(Order(4, Side.BUY, 101, 50, OrderType.FOK))
    assert sum(f.quantity for f in got) == 50
    assert eng.best_ask() is None


def test_fok_ignores_noncrossing_size():
    eng = MatchingEngine()
    eng.submit(Order(1, Side.SELL, 100, 10))
    eng.submit(Order(2, Side.SELL, 105, 100))  # enough size, wrong price
    assert eng.submit(Order(3, Side.BUY, 101, 50, OrderType.FOK)) == []


def test_cancel_removes_from_matching():
    eng = MatchingEngine()
    eng.submit(Order(1, Side.SELL, 100, 10))
    eng.submit(Order(2, Side.SELL, 100, 10))
    assert eng.cancel(1)
    got = eng.submit(Order(3, Side.BUY, 100, 10))
    assert fills(got) == [(3, 2, 100, 10)]     # cancelled order skipped
    assert not eng.cancel(999)
    assert not eng.cancel(1)                   # already gone


def test_cancelled_level_does_not_mask_best_price():
    eng = MatchingEngine()
    eng.submit(Order(1, Side.SELL, 100, 10))
    eng.submit(Order(2, Side.SELL, 101, 10))
    eng.cancel(1)
    assert eng.best_ask() == 101


def test_level_reused_after_emptying():
    eng = MatchingEngine()
    eng.submit(Order(1, Side.SELL, 100, 10))
    eng.submit(Order(2, Side.BUY, 100, 10))    # empties the 100 level
    eng.submit(Order(3, Side.SELL, 100, 20))   # recreates it
    got = eng.submit(Order(4, Side.BUY, 100, 20))
    assert fills(got) == [(4, 3, 100, 20)]


def test_fill_seq_is_global_and_monotonic():
    eng = MatchingEngine()
    eng.submit(Order(1, Side.SELL, 100, 10))
    eng.submit(Order(2, Side.SELL, 100, 10))
    eng.submit(Order(3, Side.BUY, 100, 20))
    assert [f.seq for f in eng.fills] == [1, 2]
