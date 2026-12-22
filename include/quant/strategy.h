#pragma once

#include <map>
#include <string>
#include <vector>

#include "quant/market_data.h"
#include "quant/model.h"

namespace quant {

// All settings, read from a "key = value" file. Unknown keys are an error so a
// typo can't silently run the default.
struct Config {
    // sizing and risk
    double vol_target = 0.10;    // annualized portfolio volatility to aim for
    double max_weight = 0.35;    // largest position, as a fraction of equity
    double max_gross = 1.5;      // sum of |positions| / equity
    double corr_shrink = 0.2;    // pull measured correlations toward zero
    double trade_band = 0.015;   // ignore trades smaller than this share of equity
    double dd_soft = 0.10;       // drawdown at which exposure starts shrinking
    double dd_hard = 0.20;       // drawdown at which everything is sold
    double dd_cooldown = 21;     // days flat after a hard stop (backtest only)
    double allow_short = 1;
    // models: 1 = on, 0 = off
    double use_regime = 1;
    double use_trend = 1;
    double use_return = 1;
    double regime_cut = 0.5;     // exposure removed when high vol is certain
    double trend_gain = 4;       // size change per unit of (probability - 0.5)
    double return_gain = 2;      // size change per unit of predicted return / vol
    // signal: average of the momentum lookbacks that are on
    double mom_63 = 1;
    double mom_126 = 1;
    double mom_252 = 1;
    // data and costs
    double macro_lag = 4;        // trading days before a macro value is usable
    double slippage_bps = 3;     // paid on every fill, each way
    double commission_bps = 0;
    double borrow_rate = 0.01;   // annual cost of short positions
    double margin_rate = 0.07;   // annual cost of borrowed cash
    double initial_cash = 100000;

    void set(const std::string& key, const std::string& value);
    static Config load(const std::string& path);
    void check() const;
};

constexpr std::size_t kWarmup = 253;  // closes needed before an asset can trade

// Everything known about one asset at the close of day t. The backtest, live
// signals and Python training all get features from here, so training and
// trading can't drift apart.
struct AssetView {
    bool ready = false;
    double signal = 0;  // trend in [-1, 1]
    double vol = 0;     // annualized, 63-day
    std::map<std::string, double> features;
};

struct Decision {
    std::vector<AssetView> assets;
    std::vector<double> pRegime, pTrend, predReturn;  // model outputs, NaN if unused
    std::vector<double> weights;                      // target fraction of equity
    double forecastVol = 0;
};

class Strategy {
public:
    // Keeps a reference to the panel, so the panel must outlive the strategy.
    Strategy(const Panel& panel, Macro macro, const Config& config);
    Strategy(Panel&&, Macro, const Config&) = delete;
    std::vector<AssetView> view(std::size_t t) const;
    // Uses only data up to and including the close of day t.
    Decision decide(std::size_t t, const ModelSet* models, double riskScale) const;

private:
    double ret(std::size_t t, std::size_t s) const { return logRet_[t][s]; }
    double stdev(std::size_t t, std::size_t s, std::size_t n) const;
    double correlation(std::size_t t, std::size_t a, std::size_t b, std::size_t n) const;

    const Panel& panel_;
    Macro macro_;
    Config cfg_;
    std::vector<std::vector<double>> logRet_;
};

// 1 below the soft drawdown, falling linearly to 0 at the hard one.
double drawdownScale(double drawdown, const Config& config);

// Whole-share trades that move `shares` to the target weights, skipping
// trades smaller than the band. Shared by the backtest and live trading.
std::vector<long long> ordersFor(const std::vector<double>& weights, const std::vector<long long>& shares,
                                 const std::vector<double>& prices, double equity, const Config& config);

}  // namespace quant
