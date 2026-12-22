#pragma once

#include <cmath>
#include <limits>
#include <string>
#include <vector>

namespace quant {

constexpr double kNaN = std::numeric_limits<double>::quiet_NaN();

std::vector<std::string> splitCsv(const std::string& line);
bool validDate(const std::string& date);
double finiteNumber(const std::string& value);

// Daily prices as a [date][symbol] grid. Prices should be adjusted for splits
// and dividends. On a day with no bar, the close is carried forward and the
// open is NaN, meaning "can be valued but not traded".
struct Panel {
    std::vector<std::string> dates;    // YYYY-MM-DD, ascending
    std::vector<std::string> symbols;  // sorted
    std::vector<std::vector<double>> open, close;
    std::vector<std::size_t> firstBar;  // first date index with data, per symbol

    std::size_t days() const { return dates.size(); }
    std::size_t assets() const { return symbols.size(); }
    // A copy that ends after `days` days; used to prove there is no look-ahead.
    Panel truncated(std::size_t days) const;
};

// CSV header: date,symbol,open,high,low,close,volume
Panel loadBars(const std::string& path);

// Macro series lined up with the panel and delayed: on day t the strategy sees
// the newest observation dated on or before day t - lagDays. FRED posts
// values a day or more after the date they describe, so using same-date values
// would be look-ahead. Missing values are 0.
struct Macro {
    std::vector<std::string> names;
    std::vector<std::vector<double>> values;  // [date][series]
    double at(std::size_t t, const std::string& name) const;
};

// CSV header: date,<series>,<series>... An empty path gives an empty Macro.
Macro loadMacro(const std::string& path, const Panel& panel, int lagDays);

}  // namespace quant
