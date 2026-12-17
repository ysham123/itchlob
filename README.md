<p align="center">
  <img src=".github/assets/banner.svg" alt="itch-lob — NASDAQ TotalView-ITCH 5.0 feed handler, L3 book & C++20 matching engine" width="100%" />
</p>

<p align="center">
  <img src="https://img.shields.io/badge/C%2B%2B-20-0F172A?style=flat-square&logo=cplusplus&logoColor=10B981" alt="C++20" />
  <img src="https://img.shields.io/badge/Python-Reference_Spec-0F172A?style=flat-square&logo=python&logoColor=38BDF8" alt="Python" />
  <img src="https://img.shields.io/badge/Protocol-NASDAQ_ITCH_5.0-0F172A?style=flat-square" alt="ITCH 5.0" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-0F172A?style=flat-square" alt="License: MIT" /></a>
</p>

<p align="center">
  <a href="#quickstart">Quickstart</a> ·
  <a href="#components">Components</a> ·
  <a href="#parity-testing">Parity testing</a> ·
  <a href="#benchmarks">Benchmarks</a> ·
  <a href="#design-notes">Design notes</a> ·
  <a href="https://github.com/ysham123/Real-time-market-data-dashboard">Live Dashboard UI</a>
</p>

---

NASDAQ TotalView-ITCH 5.0 feed handler, L3 order book reconstruction, and a price-time priority matching engine. A dependency-free Python reference implementation defines the semantics; a C++20 core reproduces them and is held to that contract by parity tests that replay identical event streams through both and compare every fill.

```mermaid
flowchart LR
    F["ITCH 5.0 Stream<br/>raw / .gz / synthetic"] --> P1["Python Reference<br/>parser → L3 book → engine"]
    F --> P2["C++20 Native Core<br/>zero-copy → flat ladder"]
    P1 --> V{"Fill-for-Fill<br/>Parity Tests"}
    P2 --> V
```

```
src/itchlob/            Python reference implementation
  itch_parser.py          ITCH 5.0 decoder + encoder
  order_book.py           L3 book reconstruction
  matching_engine.py      price-time priority matching
  synthetic.py            spec-conformant feed generator
cpp/                    C++ core
  itch.hpp                zero-copy frame decoder
  book.hpp                book reconstruction
  engine.hpp              flat-ladder matching engine
  bindings.cpp            pybind11 module (itchlob._native)
  replay.cpp              standalone file-replay CLI
tests/                  correctness + native/Python parity
bench/                  throughput and latency harness
```

## Quickstart

```bash
pip install -e .            # pure Python, no runtime dependencies
pytest                      # 30 tests; native parity skipped until built

pip install pybind11
make -C cpp                 # builds itchlob._native and cpp/itch_replay
pytest                      # now including parity tests
python bench/bench.py       # throughput + latency percentiles
```

Replay a real (or synthetic) ITCH file through the native core:

```bash
cpp/itch_replay 01302019.NASDAQ_ITCH50.gz AAPL
```

## Components

**Parser** — streams length-prefixed ITCH 5.0 frames from raw or gzipped
files and decodes the message types that drive a book: Add (`A`/`F`),
Execute (`E`/`C`), Cancel (`X`), Delete (`D`), Replace (`U`), System (`S`).
Everything else is skipped. A spec-conformant encoder lets the tests
validate the parser by round-trip without a multi-gigabyte sample file.

**Order book** — L3 reconstruction for one instrument: per-order state plus
aggregated price levels, best bid/ask, spread, and depth. Non-printable
executions (`C` with printable = `N`) adjust the book but are excluded from
traded volume, matching how the feed reports crosses.

**Matching engine** — the order-entry side: LIMIT, MARKET, IOC, and FOK
orders, partial fills, cancels, FIFO within each price level. The book
*replays* what an exchange said happened; the engine *decides* what happens.
Keeping them separate mirrors the real system boundary.

**C++ core** — same three components with a hot-path layout in the engine:

- flat price ladder, one slot per tick, so level lookup and best-level
  access are O(1) — no tree or heap in the match loop
- slab-allocated order pool recycled through an intrusive free list; no
  per-order allocation once the pool is warm
- intrusive doubly-linked FIFO per level: O(1) rest, O(1) fill at the head,
  O(1) cancel by unlinking anywhere in the queue

The reconstruction book keeps `std::map` levels instead, because a feed
consumer must accept any price the exchange mentions; the bounded ladder is
reserved for the engine, where the venue controls the price range.

## Parity testing

The Python implementation is the specification. The parity suite replays
20,000 random orders (all four types, interleaved cancels) through both
engines and asserts the same fills in the same order with the same
sequence numbers, plus identical best bid/ask after every operation. The
books are compared the same way on a 30,000-message synthetic feed: top of
book, ten levels of depth, traded volume, open order count.

## Benchmarks

Apple M2 Pro, Python 3.11, Apple clang 15 at `-O3`. 200,000-message
synthetic feed; engine latency sampled per order with
`time.perf_counter_ns`.

| Path                          | Throughput      | p50    | p99    | p99.9   |
|-------------------------------|-----------------|--------|--------|---------|
| Python parser                 | 0.74M msgs/s    |        |        |         |
| Python book                   | 1.2M events/s   |        |        |         |
| Python engine                 | 0.38M orders/s  | 1.7 µs | 7.0 µs | 42 µs   |
| native parser + book          | 9.7M msgs/s     |        |        |         |
| native engine (via pybind11)  | 2.1M orders/s   | 334 ns | 625 ns | 4.6 µs  |

Native engine latency is measured from Python, so every sample pays the
pybind11 call boundary; the C++-only path is faster than the table shows.
`itch_replay` on a 2M-message file (68.9 MB), parsing and building the
full book end to end, sustains 4.7M msgs/s from a raw file and 3.9M msgs/s
decompressing a gzip on the fly. Reproduce with `python bench/bench.py`.

## Design notes

- **Integer prices end to end.** ITCH prices are fixed point
  (price × 10⁴) and stay that way through every component. Float
  comparisons in a matching path fail silently and catastrophically.
- **Cancel strategy differs by layout, semantics do not.** The Python
  engine zeroes the order and lets matching sweep dead orders out lazily,
  which is the natural move when levels are array-backed deques. The C++
  engine unlinks in O(1) because intrusive lists make eager removal free.
  Parity tests pin both to identical observable behavior.
- **FOK is a pre-check.** Feasibility is decided by scanning crossing
  levels' aggregate volume before touching the book, so a killed order
  leaves no trace.
- **The parser never allocates.** The C++ decoder reads big-endian fields
  directly out of the input buffer and dispatches to a handler; partial
  frames at buffer boundaries are carried over by the caller.

## Real data

- [NASDAQ historical ITCH samples](https://emi.nasdaq.com/ITCH/Nasdaq%20ITCH/)
  — full trading days, multi-GB gzipped; both parsers stream them without
  loading into memory
- [LOBSTER sample data](https://lobsterdata.com/info/DataSamples.php) —
  reconstructed books for AAPL/AMZN/GOOG/INTC/MSFT, useful for
  cross-validating book state
- The TotalView-ITCH 5.0 specification PDF is published by NASDAQ on
  [nasdaqtrader.com](https://www.nasdaqtrader.com/Trader.aspx?id=Totalview2)

## License

MIT
