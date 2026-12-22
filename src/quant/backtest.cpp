#include "quant/backtest.h"

#include <algorithm>
#include <cmath>
#include <ostream>
#include <stdexcept>

namespace quant {

std::vector<BacktestDay> runBacktest(const Panel& panel, const Macro& macro, const ModelSchedule& models,
                                     const Config& cfg, const std::string& startDate, std::ostream* log) {
    const Strategy strategy(panel, macro, cfg);
    const std::size_t n = panel.assets();
    std::vector<long long> shares(n, 0), pending(n, 0);
    std::vector<BacktestDay> out;
    double cash = cfg.initial_cash, previous = cash, peak = cash;
    int cooldown = 0;
    if (log) *log << "date,symbol,signal,vol,p_high_vol,p_trend,pred_return,risk_scale,weight,shares,order\n";

    for (std::size_t t = static_cast<std::size_t>(std::lower_bound(panel.dates.begin(), panel.dates.end(), startDate) -
                                                  panel.dates.begin());
         t < panel.days(); ++t) {
        // 1. Yesterday's orders fill at today's open. No bar means no fill.
        double traded = 0, cost = 0;
        for (std::size_t s = 0; s < n; ++s) {
            const double open = panel.open[t][s];
            if (pending[s] == 0 || std::isnan(open)) continue;
            const double notional = static_cast<double>(pending[s]) * open;
            const double fee = std::abs(notional) * (cfg.slippage_bps + cfg.commission_bps) / 1e4;
            cash -= notional + fee;
            shares[s] += pending[s];
            traded += std::abs(notional);
            cost += fee;
        }
        // 2. Financing, then value everything at the close.
        double longs = 0, shorts = 0;
        for (std::size_t s = 0; s < n; ++s) {
            if (shares[s] == 0) continue;
            const double v = static_cast<double>(shares[s]) * panel.close[t][s];
            (v > 0 ? longs : shorts) += std::abs(v);
        }
        const double financing = (shorts * cfg.borrow_rate + std::max(0.0, -cash) * cfg.margin_rate) / 252;
        cash -= financing;
        cost += financing;
        const double equity = cash + longs - shorts;
        peak = std::max(peak, equity);
        if (!std::isfinite(equity)) throw std::runtime_error("non-finite backtest equity");
        const double drawdown = (peak - equity) / peak;
        if (equity <= 0) {
            out.push_back({panel.dates[t], equity, equity / previous - 1, kNaN, traded / previous, cost, drawdown, 0});
            break;
        }

        // 3. Drawdown control. After a hard stop, sit out, then start afresh.
        double risk = drawdownScale(drawdown, cfg);
        if (cooldown > 0) {
            risk = 0;
            if (--cooldown == 0) peak = equity;
        } else if (risk <= 0) {
            cooldown = std::max(1, static_cast<int>(cfg.dd_cooldown));
        }

        // 4. Decide tomorrow's orders from today's close.
        const Decision d = strategy.decide(t, models.on(panel.dates[t]), risk);
        pending = ordersFor(d.weights, shares, panel.close[t], equity, cfg);
        out.push_back({panel.dates[t], equity, equity / previous - 1, (longs + shorts) / equity, traded / previous, cost,
                       drawdown, d.forecastVol});
        previous = equity;
        if (log)
            for (std::size_t s = 0; s < n; ++s)
                if (d.assets[s].ready)
                    *log << panel.dates[t] << ',' << panel.symbols[s] << ',' << d.assets[s].signal << ','
                         << d.assets[s].vol << ',' << d.pRegime[s] << ',' << d.pTrend[s] << ',' << d.predReturn[s] << ','
                         << risk << ',' << d.weights[s] << ',' << shares[s] << ',' << pending[s] << '\n';
        if (equity <= 0) break;
    }
    return out;
}

Summary summarize(const std::vector<BacktestDay>& days) {
    Summary r{};
    if (days.size() < 2) return r;
    double sum = 0, sq = 0, growth = 1, turnover = 0, peak = 1;
    for (const auto& d : days) {
        sum += d.ret;
        sq += d.ret * d.ret;
        growth *= 1 + d.ret;
        turnover += d.turnover;
        r.totalCost += d.cost;
        peak = std::max(peak, growth);
        r.maxDrawdown = std::max(r.maxDrawdown, 1 - growth / peak);
    }
    const auto n = static_cast<double>(days.size());
    const double sd = std::sqrt(std::max(0.0, (sq - sum * sum / n) / (n - 1)));
    r.cagr = growth > 0 ? std::pow(growth, 252 / n) - 1 : -1;
    r.vol = sd * std::sqrt(252.0);
    r.sharpe = sd > 0 ? sum / n / sd * std::sqrt(252.0) : 0;
    r.annualTurnover = turnover * 252 / n;
    return r;
}

}  // namespace quant
