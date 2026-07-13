// L3 order book reconstruction, mirroring the Python OrderBook exactly.
// Price levels live in std::maps because a reconstruction book must accept
// any price the feed mentions; the bounded flat ladder is reserved for the
// matching engine, where the venue controls the price range.

#pragma once

#include <algorithm>
#include <cstdint>
#include <cstring>
#include <functional>
#include <map>
#include <optional>
#include <string_view>
#include <unordered_map>
#include <utility>
#include <vector>

namespace itchlob {

class Book {
public:
    using LevelView = std::pair<int64_t, int64_t>;  // price, shares

    explicit Book(std::string_view stock) {
        std::memset(stock_, ' ', sizeof stock_);
        std::memcpy(stock_, stock.data(),
                    std::min(stock.size(), sizeof stock_));
        orders_.reserve(1 << 12);
    }

    void add(uint64_t ref, char side, uint32_t shares, const uint8_t* stock,
             int64_t price) {
        if (std::memcmp(stock, stock_, sizeof stock_) != 0)
            return;
        orders_.emplace(ref, Order{price, shares, side});
        add_shares(side, price, shares);
    }

    void execute(uint64_t ref, uint32_t shares) {
        reduce(ref, shares, true);
    }

    void execute_with_price(uint64_t ref, uint32_t shares, char printable) {
        reduce(ref, shares, printable == 'Y');
    }

    void cancel(uint64_t ref, uint32_t shares) {
        reduce(ref, shares, false);
    }

    void erase(uint64_t ref) {
        auto it = orders_.find(ref);
        if (it == orders_.end())
            return;
        remove_shares(it->second.side, it->second.price, it->second.shares);
        orders_.erase(it);
    }

    void replace(uint64_t old_ref, uint64_t new_ref, uint32_t shares,
                 int64_t price) {
        auto it = orders_.find(old_ref);
        if (it == orders_.end())
            return;
        const char side = it->second.side;
        remove_shares(side, it->second.price, it->second.shares);
        orders_.erase(it);
        orders_.emplace(new_ref, Order{price, shares, side});
        add_shares(side, price, shares);
    }

    std::optional<LevelView> best_bid() const {
        if (bids_.empty())
            return std::nullopt;
        return *bids_.begin();
    }

    std::optional<LevelView> best_ask() const {
        if (asks_.empty())
            return std::nullopt;
        return *asks_.begin();
    }

    std::optional<int64_t> spread() const {
        if (bids_.empty() || asks_.empty())
            return std::nullopt;
        return asks_.begin()->first - bids_.begin()->first;
    }

    std::vector<LevelView> bid_depth(size_t n) const {
        return top(bids_, n);
    }

    std::vector<LevelView> ask_depth(size_t n) const {
        return top(asks_, n);
    }

    uint64_t executed_volume() const { return executed_volume_; }
    size_t open_orders() const { return orders_.size(); }

private:
    struct Order {
        int64_t price;
        uint32_t shares;
        char side;
    };

    template <typename Map>
    std::vector<LevelView> top(const Map& side, size_t n) const {
        std::vector<LevelView> out;
        out.reserve(n);
        for (auto it = side.begin(); it != side.end() && out.size() < n; ++it)
            out.push_back(*it);
        return out;
    }

    void add_shares(char side, int64_t price, int64_t shares) {
        if (side == 'B')
            bids_[price] += shares;
        else
            asks_[price] += shares;
    }

    void remove_shares(char side, int64_t price, int64_t shares) {
        if (side == 'B')
            drop(bids_, price, shares);
        else
            drop(asks_, price, shares);
    }

    template <typename Map>
    static void drop(Map& side, int64_t price, int64_t shares) {
        auto it = side.find(price);
        if (it == side.end())
            return;
        it->second -= shares;
        if (it->second <= 0)
            side.erase(it);
    }

    void reduce(uint64_t ref, uint32_t shares, bool printed) {
        auto it = orders_.find(ref);
        if (it == orders_.end())
            return;
        const uint32_t taken = std::min(shares, it->second.shares);
        it->second.shares -= taken;
        remove_shares(it->second.side, it->second.price, taken);
        if (printed)
            executed_volume_ += taken;
        if (it->second.shares == 0)
            orders_.erase(it);
    }

    char stock_[8];
    uint64_t executed_volume_ = 0;
    std::unordered_map<uint64_t, Order> orders_;
    std::map<int64_t, int64_t, std::greater<>> bids_;
    std::map<int64_t, int64_t> asks_;
};

// Adapts the parse() handler interface onto a Book.
struct BookFeed {
    Book& book;

    void on_system(uint64_t, char) {}
    void on_add(uint64_t, uint64_t ref, char side, uint32_t shares,
                const uint8_t* stock, int64_t price) {
        book.add(ref, side, shares, stock, price);
    }
    void on_execute(uint64_t, uint64_t ref, uint32_t shares, uint64_t) {
        book.execute(ref, shares);
    }
    void on_execute_with_price(uint64_t, uint64_t ref, uint32_t shares,
                               uint64_t, char printable, int64_t) {
        book.execute_with_price(ref, shares, printable);
    }
    void on_cancel(uint64_t, uint64_t ref, uint32_t shares) {
        book.cancel(ref, shares);
    }
    void on_delete(uint64_t, uint64_t ref) { book.erase(ref); }
    void on_replace(uint64_t, uint64_t old_ref, uint64_t new_ref,
                    uint32_t shares, int64_t price) {
        book.replace(old_ref, new_ref, shares, price);
    }
};

}  // namespace itchlob
