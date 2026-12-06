#pragma once

#include <cstdint>

#include "Order.h"

namespace orderbook {

struct Trade {
    uint64_t buyOrderId;
    uint64_t sellOrderId;
    Price price;
    uint64_t quantity;
};

}  // namespace orderbook
