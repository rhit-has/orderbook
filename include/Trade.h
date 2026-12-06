#pragma once

#include <cstdint>

namespace orderbook {

struct Trade {
    uint64_t buyOrderId;
    uint64_t sellOrderId;
    double price;
    uint64_t quantity;
};

}  // namespace orderbook
