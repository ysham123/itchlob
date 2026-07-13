import gzip
import io
import struct

from itchlob.itch_parser import (
    AddOrder, OrderCancel, OrderDelete, OrderExecuted,
    OrderExecutedWithPrice, OrderReplace, SystemEvent, encode_add,
    encode_cancel, encode_delete, encode_execute, encode_execute_with_price,
    encode_replace, encode_system_event, iter_messages,
)


def test_roundtrip_all_message_types():
    raw = (encode_system_event(500, "S")
           + encode_add(1000, 1, "B", 100, "AAPL", 150_0000)
           + encode_execute(1001, 1, 40, 900)
           + encode_execute_with_price(1002, 1, 10, 901, "N", 149_9000)
           + encode_cancel(1003, 1, 10)
           + encode_replace(1004, 1, 2, 25, 150_2000)
           + encode_delete(1005, 2))
    msgs = list(iter_messages(io.BytesIO(raw)))

    assert [type(m) for m in msgs] == [
        SystemEvent, AddOrder, OrderExecuted, OrderExecutedWithPrice,
        OrderCancel, OrderReplace, OrderDelete,
    ]
    sysev, add, ex, exp, cancel, replace, delete = msgs
    assert (sysev.timestamp, sysev.event_code) == (500, "S")
    assert (add.order_ref, add.side, add.shares, add.stock, add.price) == \
        (1, "B", 100, "AAPL", 150_0000)
    assert (ex.order_ref, ex.shares, ex.match_number) == (1, 40, 900)
    assert (exp.printable, exp.price) == ("N", 149_9000)
    assert (cancel.order_ref, cancel.shares) == (1, 10)
    assert (replace.old_order_ref, replace.new_order_ref, replace.shares,
            replace.price) == (1, 2, 25, 150_2000)
    assert delete.order_ref == 2


def test_stock_symbol_padding_stripped():
    raw = encode_add(1, 1, "S", 10, "F", 10_0000)
    (msg,) = iter_messages(io.BytesIO(raw))
    assert msg.stock == "F"


def test_unknown_message_types_skipped():
    unknown = struct.pack(">H", 5) + b"R" + b"\x00" * 4
    raw = unknown + encode_add(1, 1, "B", 10, "AAPL", 100_0000)
    msgs = list(iter_messages(io.BytesIO(raw)))
    assert len(msgs) == 1
    assert isinstance(msgs[0], AddOrder)


def test_truncated_stream_stops_cleanly():
    raw = encode_add(1, 1, "B", 10, "AAPL", 100_0000)
    assert len(list(iter_messages(io.BytesIO(raw[:-3])))) == 0
    two = raw + encode_delete(2, 1)
    assert len(list(iter_messages(io.BytesIO(two[:-1])))) == 1


def test_reads_plain_and_gzip_files(tmp_path):
    raw = (encode_add(1, 1, "B", 10, "AAPL", 100_0000)
           + encode_execute(2, 1, 5, 77))

    plain = tmp_path / "sample.itch"
    plain.write_bytes(raw)
    assert len(list(iter_messages(plain))) == 2

    gz = tmp_path / "sample.itch.gz"
    gz.write_bytes(gzip.compress(raw))
    msgs = list(iter_messages(gz))
    assert len(msgs) == 2
    assert msgs[1].shares == 5


def test_48bit_timestamp():
    ts = (1 << 40) + 12345  # does not fit in 32 bits
    raw = encode_add(ts, 1, "B", 10, "AAPL", 100_0000)
    (msg,) = iter_messages(io.BytesIO(raw))
    assert msg.timestamp == ts
