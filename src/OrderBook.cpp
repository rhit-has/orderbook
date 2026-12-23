#include "OrderBook.h"

#include <algorithm>
#include <stdexcept>
#include <string>

namespace orderbook {

void OrderBook::validate(Price price, uint64_t quantity) {
    if (quantity == 0) {
        throw std::invalid_argument("quantity must be greater than 0");
    }
    if (price <= 0) {
        throw std::invalid_argument("price must be positive, got " + std::to_string(price));
    }
}

std::vector<Trade> OrderBook::addLimitOrder(uint64_t id, Side side, Price price, uint64_t quantity) {
    validate(price, quantity);
    if (locations_.count(id) != 0) {
        throw std::invalid_argument("duplicate order id " + std::to_string(id));
    }

    if (side != Side::Buy && side != Side::Sell) throw std::invalid_argument("invalid side");
    // An uncrossed same-side level and an executable opposite level cannot coexist.
    if (quantity > UINT64_MAX - quantityAt(side, price)) throw std::overflow_error("price level quantity overflow");
    Order order(id, side, price, quantity, nextSequence_++);
    std::vector<Trade> trades = match(order);

    if (!order.isFilled()) {
        if (side == Side::Buy) {
            auto it = bids_.find(price);
            if (it == bids_.end()) it = bids_.emplace(price, PriceLevel(price)).first;
            it->second.addOrder(order);
        } else {
            auto it = asks_.find(price);
            if (it == asks_.end()) it = asks_.emplace(price, PriceLevel(price)).first;
            it->second.addOrder(order);
        }
        locations_[id] = OrderLocation{side, price};
    }

    return trades;
}

std::vector<Trade> OrderBook::match(Order& incoming) {
    std::vector<Trade> trades;

    if (incoming.side == Side::Buy) {
        while (!incoming.isFilled() && !asks_.empty()) {
            auto bestLevelIt = asks_.begin();
            if (bestLevelIt->first > incoming.price) break;  // no more crossing prices

            PriceLevel& level = bestLevelIt->second;
            while (!incoming.isFilled() && !level.empty()) {
                auto& resting = level.orders().front();
                uint64_t fillQty = std::min(incoming.remainingQuantity, resting.remainingQuantity);

                trades.push_back(Trade{incoming.id, resting.id, resting.price, fillQty});

                incoming.remainingQuantity -= fillQty;
                resting.remainingQuantity -= fillQty;

                if (resting.isFilled()) {
                    locations_.erase(resting.id);
                    level.orders().pop_front();
                }
            }
            if (level.empty()) {
                asks_.erase(bestLevelIt);
            }
        }
    } else {
        while (!incoming.isFilled() && !bids_.empty()) {
            auto bestLevelIt = bids_.begin();
            if (bestLevelIt->first < incoming.price) break;

            PriceLevel& level = bestLevelIt->second;
            while (!incoming.isFilled() && !level.empty()) {
                auto& resting = level.orders().front();
                uint64_t fillQty = std::min(incoming.remainingQuantity, resting.remainingQuantity);

                trades.push_back(Trade{resting.id, incoming.id, resting.price, fillQty});

                incoming.remainingQuantity -= fillQty;
                resting.remainingQuantity -= fillQty;

                if (resting.isFilled()) {
                    locations_.erase(resting.id);
                    level.orders().pop_front();
                }
            }
            if (level.empty()) {
                bids_.erase(bestLevelIt);
            }
        }
    }

    return trades;
}

bool OrderBook::cancelOrder(uint64_t id) {
    auto locIt = locations_.find(id);
    if (locIt == locations_.end()) return false;

    const OrderLocation loc = locIt->second;
    bool removed = false;

    if (loc.side == Side::Buy) {
        auto levelIt = bids_.find(loc.price);
        if (levelIt != bids_.end()) {
            removed = levelIt->second.removeOrder(id);
            if (levelIt->second.empty()) bids_.erase(levelIt);
        }
    } else {
        auto levelIt = asks_.find(loc.price);
        if (levelIt != asks_.end()) {
            removed = levelIt->second.removeOrder(id);
            if (levelIt->second.empty()) asks_.erase(levelIt);
        }
    }

    if (removed) locations_.erase(locIt);
    return removed;
}

std::optional<std::vector<Trade>> OrderBook::modifyOrder(uint64_t id, Price newPrice, uint64_t newQuantity) {
    // Validate before cancelling, so a bad modify doesn't destroy the order.
    validate(newPrice, newQuantity);

    auto locIt = locations_.find(id);
    if (locIt == locations_.end()) return std::nullopt;

    const Side side = locIt->second.side;
    const Price oldPrice = locIt->second.price;
    auto& level = side == Side::Buy ? bids_.at(oldPrice) : asks_.at(oldPrice);
    for (auto& order : level.orders()) {
        if (order.id != id) continue;
        if (oldPrice == newPrice && newQuantity <= order.remainingQuantity) {
            order.remainingQuantity = newQuantity;
            return std::vector<Trade>{};
        }
        const auto existing = quantityAt(side, newPrice) - (oldPrice == newPrice ? order.remainingQuantity : 0);
        if (newQuantity > UINT64_MAX - existing) throw std::overflow_error("price level quantity overflow");
        break;
    }
    if (!cancelOrder(id)) return std::nullopt;
    return addLimitOrder(id, side, newPrice, newQuantity);
}

std::optional<Price> OrderBook::bestBid() const {
    if (bids_.empty()) return std::nullopt;
    return bids_.begin()->first;
}

std::optional<Price> OrderBook::bestAsk() const {
    if (asks_.empty()) return std::nullopt;
    return asks_.begin()->first;
}

uint64_t OrderBook::quantityAt(Side side, Price price) const {
    if (side == Side::Buy) {
        auto it = bids_.find(price);
        return (it == bids_.end()) ? 0 : it->second.totalQuantity();
    }
    auto it = asks_.find(price);
    return (it == asks_.end()) ? 0 : it->second.totalQuantity();
}

std::vector<DepthLevel> OrderBook::depth(Side side, std::size_t maxLevels) const {
    const auto collect = [maxLevels](const auto& levels) {
        std::vector<DepthLevel> result;
        result.reserve(std::min(maxLevels, levels.size()));
        for (const auto& [price, level] : levels) {
            if (result.size() == maxLevels) break;
            result.push_back({price, level.totalQuantity(), level.orders().size()});
        }
        return result;
    };
    if (side == Side::Buy) return collect(bids_);
    if (side == Side::Sell) return collect(asks_);
    throw std::invalid_argument("invalid side");
}

}  // namespace orderbook
