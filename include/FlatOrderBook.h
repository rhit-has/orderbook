#pragma once

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <stdexcept>
#include <vector>

#if defined(_MSC_VER)
#include <intrin.h>
#endif

#include "Order.h"
#include "Trade.h"

namespace orderbook {

namespace detail {

inline int lowestBit(uint64_t w) {
#if defined(_MSC_VER)
    unsigned long i;
    _BitScanForward64(&i, w);
    return static_cast<int>(i);
#else
    return __builtin_ctzll(w);
#endif
}
inline int highestBit(uint64_t w) {
#if defined(_MSC_VER)
    unsigned long i;
    _BitScanReverse64(&i, w);
    return static_cast<int>(i);
#else
    return 63 - __builtin_clzll(w);
#endif
}

// Two-level bitmap of which price levels are non-empty. Finding the best price
// is a couple of bit scans instead of walking a tree.
class LevelBitmap {
public:
    explicit LevelBitmap(std::size_t n) : words_((n + 63) / 64), summary_((words_.size() + 63) / 64) {}
    void set(std::size_t i) {
        words_[i >> 6] |= bit(i);
        summary_[i >> 12] |= bit(i >> 6);
    }
    void clear(std::size_t i) {
        if ((words_[i >> 6] &= ~bit(i)) == 0) summary_[i >> 12] &= ~bit(i >> 6);
    }
    // Both return -1 when no level is set.
    int64_t lowest() const {
        for (std::size_t s = 0; s < summary_.size(); ++s)
            if (summary_[s]) {
                const std::size_t w = s * 64 + static_cast<std::size_t>(lowestBit(summary_[s]));
                return static_cast<int64_t>(w * 64) + lowestBit(words_[w]);
            }
        return -1;
    }
    int64_t highest() const {
        for (std::size_t s = summary_.size(); s-- > 0;)
            if (summary_[s]) {
                const std::size_t w = s * 64 + static_cast<std::size_t>(highestBit(summary_[s]));
                return static_cast<int64_t>(w * 64) + highestBit(words_[w]);
            }
        return -1;
    }

private:
    static uint64_t bit(std::size_t i) { return uint64_t{1} << (i & 63); }
    std::vector<uint64_t> words_, summary_;
};

// Open-addressing hash map from order id to pool slot. Fixed capacity, so it
// never allocates after construction. Deletion shifts later entries back
// rather than leaving tombstones, so lookups stay short over a long session.
class IdMap {
public:
    explicit IdMap(std::size_t maxEntries) {
        std::size_t cap = 16;
        while (cap < maxEntries * 2) cap *= 2;
        slots_.resize(cap);
        mask_ = cap - 1;
    }
    static constexpr uint32_t kNone = UINT32_MAX;

    uint32_t find(uint64_t id) const {
        for (std::size_t i = home(id);; i = (i + 1) & mask_) {
            if (slots_[i].value == kNone) return kNone;
            if (slots_[i].id == id) return slots_[i].value;
        }
    }
    void insert(uint64_t id, uint32_t value) {
        std::size_t i = home(id);
        while (slots_[i].value != kNone) i = (i + 1) & mask_;
        slots_[i] = {id, value};
    }
    void erase(uint64_t id) {
        std::size_t i = home(id);
        while (slots_[i].id != id || slots_[i].value == kNone) {
            if (slots_[i].value == kNone) return;
            i = (i + 1) & mask_;
        }
        for (std::size_t j = (i + 1) & mask_; slots_[j].value != kNone; j = (j + 1) & mask_) {
            // Move j back to i only if i still lies on j's probe path.
            if (((j - home(slots_[j].id)) & mask_) >= ((j - i) & mask_)) {
                slots_[i] = slots_[j];
                i = j;
            }
        }
        slots_[i].value = kNone;
    }

private:
    struct Slot {
        uint64_t id = 0;
        uint32_t value = kNone;
    };
    std::size_t home(uint64_t id) const {
        return static_cast<std::size_t>((id * 0x9E3779B97F4A7C15ull) >> 32) & mask_;
    }
    std::vector<Slot> slots_;
    std::size_t mask_ = 0;
};

}  // namespace detail

// Same matching rules as OrderBook, laid out for speed:
//   - price levels are a flat array indexed by (price - minPrice)
//   - orders live in a preallocated pool and link to each other by index, so
//     cancel is O(1) instead of scanning the level
//   - no heap allocation after construction
// The cost is a fixed price band and a fixed maximum number of resting orders.
// tests/test_flat_book.cpp checks it against OrderBook on random order flow.
class FlatOrderBook {
public:
    FlatOrderBook(Price minPrice, Price maxPrice, std::size_t maxOrders)
        : min_(minPrice),
          max_(maxPrice),
          bids_(checkedSize(minPrice, maxPrice)),
          asks_(bids_.size()),
          bidMap_(bids_.size()),
          askMap_(bids_.size()),
          pool_(checkedCapacity(maxOrders)),
          ids_(maxOrders) {
        for (std::size_t i = 0; i < maxOrders; ++i)
            pool_[i].next = (i + 1 < maxOrders) ? static_cast<uint32_t>(i + 1) : kNil;
        free_ = 0;
    }

    // Calls onTrade(const Trade&) for each fill, in execution order.
    // Throws like OrderBook on bad input, plus std::out_of_range outside the
    // price band and std::length_error when the pool is full.
    template <class OnTrade>
    void addLimitOrder(uint64_t id, Side side, Price price, uint64_t quantity, OnTrade&& onTrade) {
        validate(price, quantity);
        if (ids_.find(id) != kNil) throw std::invalid_argument("duplicate order id");
        if (side != Side::Buy && side != Side::Sell) throw std::invalid_argument("invalid side");
        if (quantity > UINT64_MAX - quantityAt(side, price)) throw std::overflow_error("price level quantity overflow");
        // At capacity, an immediately executable order can either fill completely
        // or free a slot before it needs to rest. A non-crossing order cannot.
        if (free_ == kNil) {
            const auto best = side == Side::Buy ? bestAsk() : bestBid();
            if (!best || (side == Side::Buy ? *best > price : *best < price))
                throw std::length_error("order pool is full");
        }
        const uint64_t left = side == Side::Buy ? match<Side::Buy>(id, price, quantity, onTrade)
                                                : match<Side::Sell>(id, price, quantity, onTrade);
        if (left > 0) rest(id, side, price, left);
    }

    bool cancelOrder(uint64_t id) {
        const uint32_t n = ids_.find(id);
        if (n == kNil) return false;
        remove(n);
        return true;
    }

    // Same-price reductions keep FIFO; other changes cancel and re-submit.
    template <class OnTrade>
    bool modifyOrder(uint64_t id, Price newPrice, uint64_t newQuantity, OnTrade&& onTrade) {
        validate(newPrice, newQuantity);
        const uint32_t n = ids_.find(id);
        if (n == kNil) return false;
        const Node& node = pool_[n];
        const Side side = node.side;
        const Price oldPrice = min_ + node.level;
        if (oldPrice == newPrice && newQuantity <= node.quantity) {
            auto& level = (side == Side::Buy ? bids_ : asks_)[node.level];
            level.quantity -= node.quantity - newQuantity;
            pool_[n].quantity = newQuantity;
            return true;
        }
        const auto existing = quantityAt(side, newPrice) - (oldPrice == newPrice ? node.quantity : 0);
        if (newQuantity > UINT64_MAX - existing) throw std::overflow_error("price level quantity overflow");
        remove(n);
        addLimitOrder(id, side, newPrice, newQuantity, onTrade);
        return true;
    }

    std::optional<Price> bestBid() const { return toPrice(bidMap_.highest()); }
    std::optional<Price> bestAsk() const { return toPrice(askMap_.lowest()); }
    uint64_t quantityAt(Side side, Price price) const {
        if (price < min_ || price > max_) return 0;
        return (side == Side::Buy ? bids_ : asks_)[index(price)].quantity;
    }

private:
    static constexpr uint32_t kNil = detail::IdMap::kNone;
    struct Node {
        uint64_t id = 0;
        uint64_t quantity = 0;
        uint32_t level = 0;
        uint32_t next = kNil;
        uint32_t prev = kNil;
        Side side = Side::Buy;
    };
    struct Level {
        uint64_t quantity = 0;
        uint32_t head = kNil;
        uint32_t tail = kNil;
    };

    static std::size_t checkedSize(Price lo, Price hi) {
        if (lo <= 0 || hi < lo) throw std::invalid_argument("bad price band");
        const auto size = static_cast<uint64_t>(hi - lo) + 1;
        if (size > kNil) throw std::invalid_argument("price band exceeds level index range");
        return static_cast<std::size_t>(size);
    }
    static std::size_t checkedCapacity(std::size_t n) {
        if (n == 0 || n >= kNil || n > SIZE_MAX / 4) throw std::invalid_argument("bad maxOrders");
        return n;
    }
    std::size_t index(Price p) const { return static_cast<std::size_t>(p - min_); }
    std::optional<Price> toPrice(int64_t i) const {
        if (i < 0) return std::nullopt;
        return min_ + i;
    }
    void validate(Price price, uint64_t quantity) const {
        if (quantity == 0) throw std::invalid_argument("quantity must be greater than 0");
        if (price <= 0) throw std::invalid_argument("price must be positive");
        if (price < min_ || price > max_) throw std::out_of_range("price outside the book's band");
    }

    template <Side S, class OnTrade>
    uint64_t match(uint64_t id, Price price, uint64_t quantity, OnTrade& onTrade) {
        const auto limit = static_cast<int64_t>(index(price));
        while (quantity > 0) {
            const int64_t best = S == Side::Buy ? askMap_.lowest() : bidMap_.highest();
            if (best < 0 || (S == Side::Buy ? best > limit : best < limit)) break;
            Level& level = (S == Side::Buy ? asks_ : bids_)[static_cast<std::size_t>(best)];
            while (quantity > 0 && level.head != kNil) {
                const uint32_t n = level.head;
                Node& resting = pool_[n];
                const uint64_t fill = std::min(quantity, resting.quantity);
                const Trade trade{S == Side::Buy ? id : resting.id, S == Side::Buy ? resting.id : id,
                                  min_ + best, fill};
                quantity -= fill;
                resting.quantity -= fill;
                level.quantity -= fill;
                if (resting.quantity == 0) remove(n);
                onTrade(trade);
            }
        }
        return quantity;
    }

    void rest(uint64_t id, Side side, Price price, uint64_t quantity) {
        const uint32_t n = free_;
        Node& node = pool_[n];
        free_ = node.next;
        const std::size_t i = index(price);
        Level& level = (side == Side::Buy ? bids_ : asks_)[i];
        node = Node{id, quantity, static_cast<uint32_t>(i), kNil, level.tail, side};
        if (level.tail == kNil) {
            level.head = n;
            (side == Side::Buy ? bidMap_ : askMap_).set(i);
        } else {
            pool_[level.tail].next = n;
        }
        level.tail = n;
        level.quantity += quantity;
        ids_.insert(id, n);
    }

    void remove(uint32_t n) {
        Node& node = pool_[n];
        Level& level = (node.side == Side::Buy ? bids_ : asks_)[node.level];
        (node.prev == kNil ? level.head : pool_[node.prev].next) = node.next;
        (node.next == kNil ? level.tail : pool_[node.next].prev) = node.prev;
        level.quantity -= node.quantity;
        if (level.head == kNil) (node.side == Side::Buy ? bidMap_ : askMap_).clear(node.level);
        ids_.erase(node.id);
        node.next = free_;
        free_ = n;
    }

    Price min_, max_;
    std::vector<Level> bids_, asks_;
    detail::LevelBitmap bidMap_, askMap_;
    std::vector<Node> pool_;
    detail::IdMap ids_;
    uint32_t free_ = kNil;
};

}  // namespace orderbook
