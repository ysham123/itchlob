// ITCH 5.0 frame decoder. Zero-copy: fields are read straight out of the
// input buffer and dispatched to a handler; nothing is heap-allocated.
// Frames are length-prefixed (2-byte big-endian) as in the NASDAQ
// historical sample files.

#pragma once

#include <cstddef>
#include <cstdint>

namespace itchlob {

inline uint16_t rd16(const uint8_t* p) {
    return static_cast<uint16_t>(p[0] << 8 | p[1]);
}

inline uint32_t rd32(const uint8_t* p) {
    return static_cast<uint32_t>(p[0]) << 24 | static_cast<uint32_t>(p[1]) << 16 |
           static_cast<uint32_t>(p[2]) << 8 | static_cast<uint32_t>(p[3]);
}

inline uint64_t rd48(const uint8_t* p) {
    return static_cast<uint64_t>(rd16(p)) << 32 | rd32(p + 2);
}

inline uint64_t rd64(const uint8_t* p) {
    return static_cast<uint64_t>(rd32(p)) << 32 | rd32(p + 4);
}

// Body layout after the 1-byte message type: stock locate (2), tracking
// number (2), timestamp (6, ns since midnight), then per-type fields.
// Prices are fixed point, price * 10^4. `stock` is the raw 8-byte
// space-padded symbol. Unknown message types are skipped but counted.
//
// Consumes complete frames only and returns the number of bytes consumed;
// a trailing partial frame is left for the caller to carry into the next
// buffer. `messages`, if given, is incremented per frame seen.
template <typename Handler>
size_t parse(const uint8_t* buf, size_t len, Handler&& h,
             size_t* messages = nullptr) {
    size_t off = 0;
    size_t count = 0;
    while (off + 2 <= len) {
        const uint16_t mlen = rd16(buf + off);
        if (off + 2 + mlen > len)
            break;
        if (mlen > 0) {
            const uint8_t* b = buf + off + 3;  // body, past length and type
            switch (buf[off + 2]) {
            case 'S':
                if (mlen >= 12)
                    h.on_system(rd48(b + 4), static_cast<char>(b[10]));
                break;
            case 'A':
                if (mlen >= 36)
                    h.on_add(rd48(b + 4), rd64(b + 10),
                             static_cast<char>(b[18]), rd32(b + 19), b + 23,
                             rd32(b + 31));
                break;
            case 'F':  // add with MPID attribution; trailing MPID ignored
                if (mlen >= 40)
                    h.on_add(rd48(b + 4), rd64(b + 10),
                             static_cast<char>(b[18]), rd32(b + 19), b + 23,
                             rd32(b + 31));
                break;
            case 'E':
                if (mlen >= 31)
                    h.on_execute(rd48(b + 4), rd64(b + 10), rd32(b + 18),
                                 rd64(b + 22));
                break;
            case 'C':
                if (mlen >= 36)
                    h.on_execute_with_price(rd48(b + 4), rd64(b + 10),
                                            rd32(b + 18), rd64(b + 22),
                                            static_cast<char>(b[30]),
                                            rd32(b + 31));
                break;
            case 'X':
                if (mlen >= 23)
                    h.on_cancel(rd48(b + 4), rd64(b + 10), rd32(b + 18));
                break;
            case 'D':
                if (mlen >= 19)
                    h.on_delete(rd48(b + 4), rd64(b + 10));
                break;
            case 'U':
                if (mlen >= 35)
                    h.on_replace(rd48(b + 4), rd64(b + 10), rd64(b + 18),
                                 rd32(b + 26), rd32(b + 30));
                break;
            default:
                break;
            }
        }
        off += 2 + mlen;
        ++count;
    }
    if (messages)
        *messages += count;
    return off;
}

}  // namespace itchlob
