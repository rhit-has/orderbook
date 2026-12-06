#pragma once

#include <cstdint>

namespace orderbook {

enum class Side { Buy, Sell };

// Prices are whole-number ticks (e.g. cents), never floating point, so two
// prices that should be equal always land on the same price level.
using Price = int64_t;

struct Order {
    uint64_t id;
    Side side;
    Price price;
    uint64_t quantity;           // original quantity
    uint64_t remainingQuantity;  // quantity still unfilled
    uint64_t sequence;           // insertion order, used for time priority

    Order(uint64_t id_, Side side_, Price price_, uint64_t quantity_, uint64_t sequence_)
        : id(id_),
          side(side_),
          price(price_),
          quantity(quantity_),
          remainingQuantity(quantity_),
          sequence(sequence_) {}

    bool isFilled() const { return remainingQuantity == 0; }
};

}  // namespace orderbook
