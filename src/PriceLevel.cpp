#include "PriceLevel.h"

#include <algorithm>

namespace orderbook {

uint64_t PriceLevel::totalQuantity() const {
    uint64_t total = 0;
    for (const auto& order : orders_) {
        total += order->remainingQuantity;
    }
    return total;
}

void PriceLevel::addOrder(const std::shared_ptr<Order>& order) { orders_.push_back(order); }

bool PriceLevel::removeOrder(uint64_t orderId) {
    auto it = std::find_if(orders_.begin(), orders_.end(),
                            [orderId](const std::shared_ptr<Order>& o) { return o->id == orderId; });
    if (it == orders_.end()) {
        return false;
    }
    orders_.erase(it);
    return true;
}

}  // namespace orderbook
