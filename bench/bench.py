# Throughput and per-order latency for both implementations.
#
#   python bench/bench.py [n_messages]
#
# Native engine latency is measured from Python, so each sample carries
# roughly a hundred nanoseconds of pybind11 call overhead; the pure C++
# figure is what itch_replay reports.

from __future__ import annotations

import io
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from itchlob.itch_parser import iter_messages
from itchlob.matching_engine import MatchingEngine, Order, OrderType, Side
from itchlob.order_book import OrderBook
from itchlob.synthetic import make_feed

try:
    from itchlob import _native
except ImportError:
    _native = None


def pct(sorted_ns: list[int], p: float) -> int:
    return sorted_ns[min(len(sorted_ns) - 1, int(len(sorted_ns) * p))]


def bench_parser(feed: bytes) -> float:
    t0 = time.perf_counter()
    n = sum(1 for _ in iter_messages(io.BytesIO(feed)))
    return n / (time.perf_counter() - t0)


def bench_py_book(feed: bytes) -> float:
    msgs = list(iter_messages(io.BytesIO(feed)))
    book = OrderBook("AAPL")
    t0 = time.perf_counter()
    for m in msgs:
        book.apply(m)
    return len(msgs) / (time.perf_counter() - t0)


def bench_native_book(feed: bytes) -> float:
    book = _native.Book("AAPL")
    t0 = time.perf_counter()
    n = book.apply(feed)
    return n / (time.perf_counter() - t0)


def order_stream(n: int, seed: int = 11) -> list[tuple]:
    rng = random.Random(seed)
    out = []
    for i in range(1, n + 1):
        side = Side.BUY if rng.random() < 0.5 else Side.SELL
        price = 150_0000 + rng.randint(-30, 30) * 100
        otype = OrderType.LIMIT if rng.random() < 0.9 else OrderType.IOC
        out.append((i, side, price, rng.randint(1, 5) * 100, otype))
    return out


def bench_py_engine(stream: list[tuple]) -> dict:
    eng = MatchingEngine()
    lat = []
    t0 = time.perf_counter()
    for order_id, side, price, qty, otype in stream:
        t = time.perf_counter_ns()
        eng.submit(Order(order_id, side, price, qty, otype))
        lat.append(time.perf_counter_ns() - t)
    wall = time.perf_counter() - t0
    lat.sort()
    return {"rate": len(stream) / wall, "fills": len(eng.fills), "lat": lat}


def bench_native_engine(stream: list[tuple]) -> dict:
    sides = {Side.BUY: _native.Side.BUY, Side.SELL: _native.Side.SELL}
    types = {OrderType.LIMIT: _native.OrderType.LIMIT,
             OrderType.IOC: _native.OrderType.IOC}
    converted = [(i, sides[s], p, q, types[t]) for i, s, p, q, t in stream]
    eng = _native.Engine(min_price=140_0000, max_price=160_0000, tick=100)
    submit = eng.submit
    lat = []
    t0 = time.perf_counter()
    for order_id, side, price, qty, otype in converted:
        t = time.perf_counter_ns()
        submit(order_id, side, price, qty, otype)
        lat.append(time.perf_counter_ns() - t)
    wall = time.perf_counter() - t0
    lat.sort()
    return {"rate": len(stream) / wall, "fills": eng.fill_count(),
            "lat": lat}


def report_engine(name: str, r: dict) -> None:
    lat = r["lat"]
    print(f"{name:<22}{r['rate']:>12,.0f} orders/s   "
          f"p50 {pct(lat, 0.50):>6,} ns   p99 {pct(lat, 0.99):>6,} ns   "
          f"p99.9 {pct(lat, 0.999):>7,} ns   ({r['fills']:,} fills)")


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 200_000
    feed = make_feed(n)
    print(f"synthetic feed: {n:,} messages, {len(feed):,} bytes\n")

    print(f"{'python parser':<22}{bench_parser(feed):>12,.0f} msgs/s")
    print(f"{'python book':<22}{bench_py_book(feed):>12,.0f} events/s")
    if _native:
        print(f"{'native parser+book':<22}{bench_native_book(feed):>12,.0f}"
              " msgs/s")
    print()

    stream = order_stream(n)
    report_engine("python engine", bench_py_engine(stream))
    if _native:
        report_engine("native engine", bench_native_engine(stream))
    else:
        print("native module not built; run `make -C cpp` to compare")


if __name__ == "__main__":
    main()
