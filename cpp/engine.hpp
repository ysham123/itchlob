// Price-time priority matching engine, hot-path layout:
//
//   - flat price ladder: one Level per tick in [min_price, max_price],
//     indexed by (price - min_price) / tick, so best-level access and
//     level lookup are O(1) with no tree or heap in the match loop
//   - slab-allocated order pool: orders live in one contiguous vector,
//     recycled through an intrusive free list; no per-order allocation
//     once the pool is warm
//   - intrusive doubly-linked FIFO per level: O(1) rest at the tail,
//     O(1) fill at the head, O(1) cancel by unlinking anywhere
//
// Semantics match the Python MatchingEngine exactly; the parity tests
// replay identical order streams through both and compare every fill.

#pragma once

#include <algorithm>
#include <cstdint>
#include <optional>
#include <stdexcept>
#include <unordered_map>
#include <vector>

namespace itchlob {

enum class Side : uint8_t { Buy, Sell };
enum class OrderType : uint8_t { Limit, Market, Ioc, Fok };

struct Fill {
    uint64_t taker_id;
    uint64_t maker_id;
    int64_t price;
    uint32_t quantity;
    uint64_t seq;
};

class Engine {
public:
    Engine(int64_t min_price, int64_t max_price, int64_t tick)
        : min_price_(min_price), tick_(tick) {
        if (tick <= 0 || max_price < min_price ||
            (max_price - min_price) % tick != 0)
            throw std::invalid_argument("invalid price ladder");
        n_levels_ = static_cast<int32_t>((max_price - min_price) / tick) + 1;
        bids_.resize(n_levels_);
        asks_.resize(n_levels_);
        pool_.reserve(1 << 16);
        index_.reserve(1 << 16);
        fills_.reserve(1 << 16);
    }

    size_t submit(uint64_t id, Side side, int64_t price, uint32_t quantity,
                  OrderType type = OrderType::Limit) {
        const int32_t limit =
            type == OrderType::Market ? -1 : to_level(price);
        if (type == OrderType::Fok && !can_fill(side, limit, quantity))
            return 0;
        const size_t before = fills_.size();
        const uint32_t remaining = match(id, side, limit, quantity, type);
        if (remaining > 0 && type == OrderType::Limit)
            rest(id, side, limit, remaining);
        return fills_.size() - before;
    }

    bool cancel(uint64_t id) {
        auto it = index_.find(id);
        if (it == index_.end())
            return false;
        const uint32_t slot = it->second;
        const Side side = pool_[slot].side;
        const int32_t level = pool_[slot].level;
        index_.erase(it);
        remove(slot);
        int32_t& best = side == Side::Buy ? best_bid_ : best_ask_;
        if (best == level && ladder(side)[level].head == kNil)
            best = next_occupied(side, level);
        return true;
    }

    std::optional<int64_t> best_bid() const {
        if (best_bid_ < 0)
            return std::nullopt;
        return from_level(best_bid_);
    }

    std::optional<int64_t> best_ask() const {
        if (best_ask_ < 0)
            return std::nullopt;
        return from_level(best_ask_);
    }

    uint64_t level_volume(Side side, int64_t price) const {
        return ladder(side)[to_level(price)].total;
    }

    const std::vector<Fill>& fills() const { return fills_; }
    size_t fill_count() const { return fills_.size(); }
    size_t open_orders() const { return index_.size(); }

private:
    static constexpr uint32_t kNil = 0xffffffffu;

    struct Node {
        uint64_t id;
        uint32_t remaining;
        uint32_t prev;
        uint32_t next;
        int32_t level;
        Side side;
    };

    struct Level {
        uint32_t head = kNil;
        uint32_t tail = kNil;
        uint64_t total = 0;
    };

    int32_t to_level(int64_t price) const {
        const int64_t offset = price - min_price_;
        if (offset < 0 || offset % tick_ != 0 ||
            offset / tick_ >= n_levels_)
            throw std::out_of_range("price outside ladder");
        return static_cast<int32_t>(offset / tick_);
    }

    int64_t from_level(int32_t level) const {
        return min_price_ + static_cast<int64_t>(level) * tick_;
    }

    std::vector<Level>& ladder(Side side) {
        return side == Side::Buy ? bids_ : asks_;
    }

    const std::vector<Level>& ladder(Side side) const {
        return side == Side::Buy ? bids_ : asks_;
    }

    // Next non-empty level walking away from the touch: down for bids,
    // up for asks. Bounded by ladder size, O(1) amortized in practice.
    int32_t next_occupied(Side side, int32_t from) const {
        if (side == Side::Buy) {
            if (bid_orders_ == 0)
                return -1;
            for (int32_t i = from - 1; i >= 0; --i)
                if (bids_[i].head != kNil)
                    return i;
        } else {
            if (ask_orders_ == 0)
                return -1;
            for (int32_t i = from + 1; i < n_levels_; ++i)
                if (asks_[i].head != kNil)
                    return i;
        }
        return -1;
    }

    uint32_t alloc() {
        if (free_ != kNil) {
            const uint32_t slot = free_;
            free_ = pool_[slot].next;
            return slot;
        }
        pool_.emplace_back();
        return static_cast<uint32_t>(pool_.size() - 1);
    }

    // Unlink a node from its level and recycle the slot. Does not touch
    // the best pointers; callers fix those up.
    void remove(uint32_t slot) {
        Node& node = pool_[slot];
        Level& level = ladder(node.side)[node.level];
        level.total -= node.remaining;
        if (node.prev != kNil)
            pool_[node.prev].next = node.next;
        else
            level.head = node.next;
        if (node.next != kNil)
            pool_[node.next].prev = node.prev;
        else
            level.tail = node.prev;
        (node.side == Side::Buy ? bid_orders_ : ask_orders_)--;
        node.next = free_;
        free_ = slot;
    }

    void rest(uint64_t id, Side side, int32_t level_idx, uint32_t remaining) {
        const uint32_t slot = alloc();
        pool_[slot] = Node{id, remaining, kNil, kNil, level_idx, side};
        Level& level = ladder(side)[level_idx];
        if (level.tail == kNil) {
            level.head = level.tail = slot;
        } else {
            pool_[level.tail].next = slot;
            pool_[slot].prev = level.tail;
            level.tail = slot;
        }
        level.total += remaining;
        index_[id] = slot;
        if (side == Side::Buy) {
            ++bid_orders_;
            if (level_idx > best_bid_)
                best_bid_ = level_idx;
        } else {
            ++ask_orders_;
            if (best_ask_ < 0 || level_idx < best_ask_)
                best_ask_ = level_idx;
        }
    }

    bool crosses(Side side, int32_t limit, OrderType type,
                 int32_t maker_level) const {
        if (type == OrderType::Market)
            return true;
        return side == Side::Buy ? maker_level <= limit
                                 : maker_level >= limit;
    }

    uint32_t match(uint64_t taker_id, Side side, int32_t limit,
                   uint32_t quantity, OrderType type) {
        const Side contra_side = side == Side::Buy ? Side::Sell : Side::Buy;
        std::vector<Level>& contra = ladder(contra_side);
        int32_t& best = side == Side::Buy ? best_ask_ : best_bid_;
        while (quantity > 0 && best >= 0 &&
               crosses(side, limit, type, best)) {
            Level& level = contra[best];
            const int64_t price = from_level(best);
            while (quantity > 0 && level.head != kNil) {
                const uint32_t slot = level.head;
                Node& maker = pool_[slot];
                const uint32_t take = std::min(quantity, maker.remaining);
                quantity -= take;
                maker.remaining -= take;
                level.total -= take;
                fills_.push_back(
                    {taker_id, maker.id, price, take, ++seq_});
                if (maker.remaining == 0) {
                    index_.erase(maker.id);
                    remove(slot);
                }
            }
            if (level.head == kNil)
                best = next_occupied(contra_side, best);
        }
        return quantity;
    }

    bool can_fill(Side side, int32_t limit, uint32_t quantity) const {
        const Side contra_side = side == Side::Buy ? Side::Sell : Side::Buy;
        const std::vector<Level>& contra = ladder(contra_side);
        int64_t needed = quantity;
        int32_t idx = side == Side::Buy ? best_ask_ : best_bid_;
        while (idx >= 0 && crosses(side, limit, OrderType::Fok, idx)) {
            needed -= static_cast<int64_t>(contra[idx].total);
            if (needed <= 0)
                return true;
            idx = next_occupied(contra_side, idx);
        }
        return false;
    }

    int64_t min_price_;
    int64_t tick_;
    int32_t n_levels_;
    int32_t best_bid_ = -1;
    int32_t best_ask_ = -1;
    size_t bid_orders_ = 0;
    size_t ask_orders_ = 0;
    uint64_t seq_ = 0;
    uint32_t free_ = kNil;
    std::vector<Level> bids_;
    std::vector<Level> asks_;
    std::vector<Node> pool_;
    std::vector<Fill> fills_;
    std::unordered_map<uint64_t, uint32_t> index_;
};

}  // namespace itchlob
