#pragma once

#include <iosfwd>
#include <string>
#include <vector>

#include "quant/strategy.h"

namespace quant {

struct BacktestDay {
    std::string date;
    double equity, ret, gross, turnover, cost, drawdown, forecastVol;
};

// Decides at each close, fills at the next open plus slippage. Trading starts
// on the first day >= startDate. Pass a stream to log every decision.
std::vector<BacktestDay> runBacktest(const Panel& panel, const Macro& macro, const ModelSchedule& models,
                                     const Config& config, const std::string& startDate, std::ostream* log);

struct Summary {
    double cagr, vol, sharpe, maxDrawdown, annualTurnover, totalCost;
};
Summary summarize(const std::vector<BacktestDay>& days);

}  // namespace quant
