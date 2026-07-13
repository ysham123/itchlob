// Replays an ITCH 5.0 file (raw or gzipped) through the native parser and,
// if a symbol is given, reconstructs that instrument's book. Prints message
// counts, throughput, and the final top of book.
//
//   itch_replay <file[.itch|.itch.gz]> [SYMBOL]

#include <zlib.h>

#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <vector>

#include "book.hpp"
#include "itch.hpp"

namespace {

struct Counter {
    itchlob::Book* book;
    uint64_t adds = 0, executes = 0, cancels = 0, deletes = 0, replaces = 0;

    void on_system(uint64_t, char) {}
    void on_add(uint64_t, uint64_t ref, char side, uint32_t shares,
                const uint8_t* stock, int64_t price) {
        ++adds;
        if (book)
            book->add(ref, side, shares, stock, price);
    }
    void on_execute(uint64_t, uint64_t ref, uint32_t shares, uint64_t) {
        ++executes;
        if (book)
            book->execute(ref, shares);
    }
    void on_execute_with_price(uint64_t, uint64_t ref, uint32_t shares,
                               uint64_t, char printable, int64_t) {
        ++executes;
        if (book)
            book->execute_with_price(ref, shares, printable);
    }
    void on_cancel(uint64_t, uint64_t ref, uint32_t shares) {
        ++cancels;
        if (book)
            book->cancel(ref, shares);
    }
    void on_delete(uint64_t, uint64_t ref) {
        ++deletes;
        if (book)
            book->erase(ref);
    }
    void on_replace(uint64_t, uint64_t old_ref, uint64_t new_ref,
                    uint32_t shares, int64_t price) {
        ++replaces;
        if (book)
            book->replace(old_ref, new_ref, shares, price);
    }
};

}  // namespace

int main(int argc, char** argv) {
    if (argc < 2 || argc > 3) {
        std::fprintf(stderr, "usage: %s <file[.gz]> [SYMBOL]\n", argv[0]);
        return 2;
    }

    gzFile in = gzopen(argv[1], "rb");  // reads plain files transparently
    if (!in) {
        std::fprintf(stderr, "cannot open %s\n", argv[1]);
        return 1;
    }
    gzbuffer(in, 1 << 20);

    itchlob::Book book(argc == 3 ? argv[2] : "");
    Counter counter{argc == 3 ? &book : nullptr};

    std::vector<uint8_t> buf(1 << 20);
    size_t have = 0;
    size_t messages = 0;
    uint64_t bytes = 0;
    const auto start = std::chrono::steady_clock::now();

    for (;;) {
        const int n = gzread(in, buf.data() + have,
                             static_cast<unsigned>(buf.size() - have));
        if (n < 0) {
            std::fprintf(stderr, "read error in %s\n", argv[1]);
            gzclose(in);
            return 1;
        }
        have += static_cast<size_t>(n);
        bytes += static_cast<uint64_t>(n);
        if (have == 0)
            break;

        const size_t consumed =
            itchlob::parse(buf.data(), have, counter, &messages);
        if (consumed == 0 && n == 0) {
            std::fprintf(stderr, "trailing partial frame (%zu bytes)\n",
                         have);
            break;
        }
        if (consumed == 0 && have == buf.size()) {
            std::fprintf(stderr, "frame larger than %zu-byte buffer\n",
                         buf.size());
            gzclose(in);
            return 1;
        }
        std::memmove(buf.data(), buf.data() + consumed, have - consumed);
        have -= consumed;
        if (n == 0 && have == 0)
            break;
    }
    gzclose(in);

    const std::chrono::duration<double> elapsed =
        std::chrono::steady_clock::now() - start;

    std::printf("%zu messages (%.1f MB) in %.3f s  ->  %.2fM msgs/s\n",
                messages, static_cast<double>(bytes) / 1e6, elapsed.count(),
                messages / elapsed.count() / 1e6);
    std::printf("adds %llu  executes %llu  cancels %llu  deletes %llu  "
                "replaces %llu\n",
                (unsigned long long)counter.adds,
                (unsigned long long)counter.executes,
                (unsigned long long)counter.cancels,
                (unsigned long long)counter.deletes,
                (unsigned long long)counter.replaces);

    if (counter.book) {
        std::printf("%s: %zu open orders, executed volume %llu\n", argv[2],
                    book.open_orders(),
                    (unsigned long long)book.executed_volume());
        if (const auto bid = book.best_bid())
            std::printf("  best bid %lld x %lld\n",
                        (long long)bid->first, (long long)bid->second);
        if (const auto ask = book.best_ask())
            std::printf("  best ask %lld x %lld\n",
                        (long long)ask->first, (long long)ask->second);
    }
    return 0;
}
