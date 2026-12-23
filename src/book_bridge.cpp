// One order book per process. Each input line produces one flushed JSON reply.
#include "OrderBook.h"

#include <charconv>
#include <iomanip>
#include <iostream>
#include <iterator>
#include <sstream>
#include <stdexcept>
#include <string>
#include <utility>

namespace {
using namespace orderbook;

template <class T>
T number(const std::string& token) {
    T value{};
    const char* end = token.data() + token.size();
    const auto parsed = std::from_chars(token.data(), end, value);
    if (parsed.ec != std::errc{} || parsed.ptr != end) throw std::invalid_argument("invalid integer");
    return value;
}

// Validate the entire command before passing it to the matching engine.
std::vector<Trade> execute(OrderBook& book, const std::string& line) {
    std::istringstream input(line);
    const std::vector<std::string> args{std::istream_iterator<std::string>(input), {}};
    if (args.size() == 1 && args[0] == "snapshot") return {};
    if (args.size() == 1 && args[0] == "reset") {
        book = OrderBook{};
        return {};
    }
    if (args.size() == 5 && args[0] == "add") {
        if (args[2] != "buy" && args[2] != "sell") throw std::invalid_argument("invalid side");
        const auto side = args[2] == "buy" ? Side::Buy : Side::Sell;
        return book.addLimitOrder(number<uint64_t>(args[1]), side, number<Price>(args[3]), number<uint64_t>(args[4]));
    }
    if (args.size() == 4 && args[0] == "modify") {
        auto fills = book.modifyOrder(number<uint64_t>(args[1]), number<Price>(args[2]), number<uint64_t>(args[3]));
        if (!fills) throw std::invalid_argument("unknown order id");
        return std::move(*fills);
    }
    if (args.size() == 2 && args[0] == "cancel") {
        if (!book.cancelOrder(number<uint64_t>(args[1]))) throw std::invalid_argument("unknown order id");
        return {};
    }
    throw std::invalid_argument("invalid command");
}

void writeLevels(const std::vector<DepthLevel>& levels) {
    std::cout << '[';
    for (std::size_t i = 0; i < levels.size(); ++i) {
        if (i) std::cout << ',';
        std::cout << '[' << levels[i].price << ',' << levels[i].quantity << ']';
    }
    std::cout << ']';
}

void writeReply(const OrderBook& book, const std::vector<Trade>& fills) {
    constexpr std::size_t maxLevels = 50;
    std::cout << R"({"bids":)";
    writeLevels(book.depth(Side::Buy, maxLevels));
    std::cout << R"(,"asks":)";
    writeLevels(book.depth(Side::Sell, maxLevels));
    std::cout << R"(,"fills":[)";
    for (std::size_t i = 0; i < fills.size(); ++i) {
        if (i) std::cout << ',';
        const auto& t = fills[i];
        std::cout << '[' << t.buyOrderId << ',' << t.sellOrderId << ',' << t.price << ',' << t.quantity << ']';
    }
    std::cout << "]}";
}

void writeError(const std::exception& error) {
    std::cout << R"({"error":)" << std::quoted(error.what()) << '}';
}
}  // namespace

int main() {
    orderbook::OrderBook book;
    std::string line;
    while (std::getline(std::cin, line)) {
        try {
            const auto fills = execute(book, line);
            writeReply(book, fills);
        } catch (const std::invalid_argument& error) {
            writeError(error);
        } catch (const std::overflow_error& error) {
            writeError(error);
        }
        std::cout << std::endl;
    }
}
