# NASDAQ TotalView-ITCH 5.0 decoder for the file format used by the
# historical samples on emi.nasdaq.com: each message is preceded by a
# 2-byte big-endian length. Only the message types needed for order book
# reconstruction are decoded; everything else is skipped.

from __future__ import annotations

import gzip
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Iterator, Union


@dataclass(frozen=True, slots=True)
class SystemEvent:
    timestamp: int
    event_code: str


@dataclass(frozen=True, slots=True)
class AddOrder:
    timestamp: int
    order_ref: int
    side: str
    shares: int
    stock: str
    price: int


@dataclass(frozen=True, slots=True)
class OrderExecuted:
    timestamp: int
    order_ref: int
    shares: int
    match_number: int


@dataclass(frozen=True, slots=True)
class OrderExecutedWithPrice:
    timestamp: int
    order_ref: int
    shares: int
    match_number: int
    printable: str
    price: int


@dataclass(frozen=True, slots=True)
class OrderCancel:
    timestamp: int
    order_ref: int
    shares: int


@dataclass(frozen=True, slots=True)
class OrderDelete:
    timestamp: int
    order_ref: int


@dataclass(frozen=True, slots=True)
class OrderReplace:
    timestamp: int
    old_order_ref: int
    new_order_ref: int
    shares: int
    price: int


ItchMessage = Union[
    SystemEvent, AddOrder, OrderExecuted, OrderExecutedWithPrice,
    OrderCancel, OrderDelete, OrderReplace,
]

# Fixed-width message tails, after the 1-byte type. Every message starts
# with stock locate (H), tracking number (H), and a 48-bit timestamp (6s):
# nanoseconds since midnight. Prices are fixed point, price * 10^4.
_FMT_S = struct.Struct(">HH6sc")         # System Event
_FMT_A = struct.Struct(">HH6sQcI8sI")    # Add Order
_FMT_F = struct.Struct(">HH6sQcI8sI4s")  # Add Order with MPID attribution
_FMT_E = struct.Struct(">HH6sQIQ")       # Order Executed
_FMT_C = struct.Struct(">HH6sQIQcI")     # Order Executed With Price
_FMT_X = struct.Struct(">HH6sQI")        # Order Cancel (partial)
_FMT_D = struct.Struct(">HH6sQ")         # Order Delete
_FMT_U = struct.Struct(">HH6sQQII")      # Order Replace

_LEN = struct.Struct(">H")


def _ts(raw: bytes) -> int:
    return int.from_bytes(raw, "big")


def decode(msg_type: bytes, body: bytes) -> ItchMessage | None:
    if msg_type == b"A":
        _, _, ts, ref, side, shares, stock, price = _FMT_A.unpack(body)
        return AddOrder(_ts(ts), ref, side.decode(), shares,
                        stock.decode().rstrip(), price)
    if msg_type == b"F":
        _, _, ts, ref, side, shares, stock, price, _ = _FMT_F.unpack(body)
        return AddOrder(_ts(ts), ref, side.decode(), shares,
                        stock.decode().rstrip(), price)
    if msg_type == b"E":
        _, _, ts, ref, shares, match = _FMT_E.unpack(body)
        return OrderExecuted(_ts(ts), ref, shares, match)
    if msg_type == b"C":
        _, _, ts, ref, shares, match, printable, price = _FMT_C.unpack(body)
        return OrderExecutedWithPrice(_ts(ts), ref, shares, match,
                                      printable.decode(), price)
    if msg_type == b"X":
        _, _, ts, ref, shares = _FMT_X.unpack(body)
        return OrderCancel(_ts(ts), ref, shares)
    if msg_type == b"D":
        _, _, ts, ref = _FMT_D.unpack(body)
        return OrderDelete(_ts(ts), ref)
    if msg_type == b"U":
        _, _, ts, old_ref, new_ref, shares, price = _FMT_U.unpack(body)
        return OrderReplace(_ts(ts), old_ref, new_ref, shares, price)
    if msg_type == b"S":
        _, _, ts, code = _FMT_S.unpack(body)
        return SystemEvent(_ts(ts), code.decode())
    return None


def iter_messages(source: str | Path | BinaryIO) -> Iterator[ItchMessage]:
    if isinstance(source, (str, Path)):
        path = Path(source)
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rb") as f:
            yield from _iter_stream(f)
    else:
        yield from _iter_stream(source)


def _iter_stream(f: BinaryIO) -> Iterator[ItchMessage]:
    read = f.read
    while True:
        header = read(2)
        if len(header) < 2:
            return
        (length,) = _LEN.unpack(header)
        payload = read(length)
        if len(payload) < length:
            return
        msg = decode(payload[:1], payload[1:])
        if msg is not None:
            yield msg


# Encoders, used by the tests and the benchmark harness to produce
# spec-conformant bytes without a multi-gigabyte sample file on hand.

def _frame(msg_type: bytes, body: bytes) -> bytes:
    payload = msg_type + body
    return _LEN.pack(len(payload)) + payload


def encode_system_event(ts: int, code: str) -> bytes:
    return _frame(b"S", _FMT_S.pack(0, 0, ts.to_bytes(6, "big"),
                                    code.encode()))


def encode_add(ts: int, ref: int, side: str, shares: int, stock: str,
               price: int) -> bytes:
    return _frame(b"A", _FMT_A.pack(0, 0, ts.to_bytes(6, "big"), ref,
                                    side.encode(), shares,
                                    stock.ljust(8).encode(), price))


def encode_execute(ts: int, ref: int, shares: int, match: int) -> bytes:
    return _frame(b"E", _FMT_E.pack(0, 0, ts.to_bytes(6, "big"), ref,
                                    shares, match))


def encode_execute_with_price(ts: int, ref: int, shares: int, match: int,
                              printable: str, price: int) -> bytes:
    return _frame(b"C", _FMT_C.pack(0, 0, ts.to_bytes(6, "big"), ref,
                                    shares, match, printable.encode(), price))


def encode_cancel(ts: int, ref: int, shares: int) -> bytes:
    return _frame(b"X", _FMT_X.pack(0, 0, ts.to_bytes(6, "big"), ref, shares))


def encode_delete(ts: int, ref: int) -> bytes:
    return _frame(b"D", _FMT_D.pack(0, 0, ts.to_bytes(6, "big"), ref))


def encode_replace(ts: int, old_ref: int, new_ref: int, shares: int,
                   price: int) -> bytes:
    return _frame(b"U", _FMT_U.pack(0, 0, ts.to_bytes(6, "big"), old_ref,
                                    new_ref, shares, price))
