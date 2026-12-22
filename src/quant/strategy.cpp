#include "quant/strategy.h"

#include <algorithm>
#include <cctype>
#include <limits>
#include <fstream>
#include <stdexcept>
#include <utility>

namespace quant {

static double clip(double x, double lo, double hi) { return std::max(lo, std::min(hi, x)); }
static double sign(double x) { return x > 0 ? 1 : (x < 0 ? -1 : 0); }

void Config::set(const std::string& key, const std::string& value) {
    const std::map<std::string, double*> fields = {
        {"vol_target", &vol_target}, {"max_weight", &max_weight}, {"max_gross", &max_gross},
        {"corr_shrink", &corr_shrink}, {"trade_band", &trade_band}, {"dd_soft", &dd_soft},
        {"dd_hard", &dd_hard}, {"dd_cooldown", &dd_cooldown}, {"allow_short", &allow_short},
        {"use_regime", &use_regime}, {"use_trend", &use_trend}, {"use_return", &use_return},
        {"regime_cut", &regime_cut}, {"trend_gain", &trend_gain}, {"return_gain", &return_gain},
        {"mom_63", &mom_63}, {"mom_126", &mom_126}, {"mom_252", &mom_252}, {"macro_lag", &macro_lag},
        {"slippage_bps", &slippage_bps}, {"commission_bps", &commission_bps}, {"borrow_rate", &borrow_rate},
        {"margin_rate", &margin_rate}, {"initial_cash", &initial_cash}};
    const auto it = fields.find(key);
    if (it == fields.end()) throw std::invalid_argument("unknown setting '" + key + "'");
    std::size_t used = 0;
    double v = 0;
    try { v = std::stod(value, &used); } catch (const std::exception&) {}
    if (used == 0 || used != value.size() || !std::isfinite(v))
        throw std::invalid_argument("setting " + key + " needs a number, got '" + value + "'");
    *it->second = v;
}

Config Config::load(const std::string& path) {
    std::ifstream in(path);
    if (!in) throw std::runtime_error("cannot open " + path);
    Config c;
    std::string line;
    while (std::getline(in, line)) {
        line = line.substr(0, line.find('#'));
        std::string s;
        for (char ch : line)
            if (!std::isspace(static_cast<unsigned char>(ch))) s += ch;
        if (s.empty()) continue;
        const auto eq = s.find('=');
        if (eq == std::string::npos) throw std::runtime_error(path + ": expected key = value: " + line);
        c.set(s.substr(0, eq), s.substr(eq + 1));
    }
    return c;
}

void Config::check() const {
    if (!(vol_target > 0 && max_weight > 0 && max_gross > 0 && initial_cash > 0))
        throw std::invalid_argument("vol_target, max_weight, max_gross and initial_cash must be positive");
    if (!(dd_soft >= 0 && dd_hard > dd_soft)) throw std::invalid_argument("need 0 <= dd_soft < dd_hard");
    auto unit = [](double x) { return x >= 0 && x <= 1; };
    auto nonneg = [](double x) { return std::isfinite(x) && x >= 0; };
    if (!unit(corr_shrink) || !unit(regime_cut) || !unit(dd_hard) || !unit(trade_band))
        throw std::invalid_argument("risk fractions must be in [0,1]");
    for (double x : {allow_short, use_regime, use_trend, use_return})
        if (x != 0 && x != 1) throw std::invalid_argument("switches must be 0 or 1");
    for (double x : {mom_63, mom_126, mom_252, trend_gain, return_gain, slippage_bps, commission_bps, borrow_rate, margin_rate})
        if (!nonneg(x)) throw std::invalid_argument("invalid negative or non-finite setting");
    if (!(mom_63 + mom_126 + mom_252 > 0) || !std::isfinite(mom_63 + mom_126 + mom_252))
        throw std::invalid_argument("invalid momentum weights");
    for (double x : {macro_lag, dd_cooldown})
        if (!nonneg(x) || x != std::floor(x) || x > std::numeric_limits<int>::max())
            throw std::invalid_argument("lag and cooldown must be non-negative integers");
    for (double x : {vol_target, max_weight, max_gross, initial_cash})
        if (!std::isfinite(x)) throw std::invalid_argument("non-finite sizing setting");
}

double drawdownScale(double dd, const Config& c) { return clip((c.dd_hard - dd) / (c.dd_hard - c.dd_soft), 0, 1); }

Strategy::Strategy(const Panel& panel, Macro macro, const Config& config)
    : panel_(panel), macro_(std::move(macro)), cfg_(config), logRet_(panel.days(), std::vector<double>(panel.assets(), 0.0)) {
    cfg_.check();
    for (std::size_t t = 1; t < panel.days(); ++t)
        for (std::size_t s = 0; s < panel.assets(); ++s)
            if (t > panel.firstBar[s]) logRet_[t][s] = std::log(panel.close[t][s] / panel.close[t - 1][s]);
}

// Daily standard deviation of the last n log returns, including day t.
double Strategy::stdev(std::size_t t, std::size_t s, std::size_t n) const {
    double sum = 0, sq = 0;
    for (std::size_t i = t + 1 - n; i <= t; ++i) {
        sum += ret(i, s);
        sq += ret(i, s) * ret(i, s);
    }
    const auto m = static_cast<double>(n);
    return std::sqrt(std::max(0.0, (sq - sum * sum / m) / (m - 1)));
}

double Strategy::correlation(std::size_t t, std::size_t a, std::size_t b, std::size_t n) const {
    double x = 0, y = 0, xx = 0, yy = 0, xy = 0;
    for (std::size_t i = t + 1 - n; i <= t; ++i) {
        const double u = ret(i, a), v = ret(i, b);
        x += u; y += v; xx += u * u; yy += v * v; xy += u * v;
    }
    const auto m = static_cast<double>(n);
    const double d = (xx - x * x / m) * (yy - y * y / m);
    return d > 0 ? (xy - x * y / m) / std::sqrt(d) : 0;
}

std::vector<AssetView> Strategy::view(std::size_t t) const {
    if (t >= panel_.days()) throw std::out_of_range("strategy date index");
    const std::size_t n = panel_.assets();
    std::vector<AssetView> out(n);
    std::vector<std::map<std::string, double>> mom(n);
    double breadth = 0, count = 0;
    for (std::size_t s = 0; s < n; ++s) {
        if (t < panel_.firstBar[s] || t - panel_.firstBar[s] + 1 < kWarmup) continue;
        // A forward-filled close is for valuation only, not a trading signal.
        if (!std::isfinite(panel_.open[t][s])) continue;
        const double daily = stdev(t, s, 63);
        if (!(daily > 1e-6)) continue;
        AssetView& a = out[s];
        a.ready = true;
        a.vol = daily * std::sqrt(252.0);
        // Momentum in standard deviations: return / (daily vol * sqrt(days)).
        for (const auto& [name, days] : {std::pair<const char*, std::size_t>{"mom21", 21}, {"mom63", 63}, {"mom126", 126}, {"mom252", 252}})
            mom[s][name] = std::log(panel_.close[t][s] / panel_.close[t - days][s]) / (daily * std::sqrt(static_cast<double>(days)));
        const double w = cfg_.mom_63 + cfg_.mom_126 + cfg_.mom_252;
        a.signal = (cfg_.mom_63 * clip(mom[s]["mom63"], -1, 1) + cfg_.mom_126 * clip(mom[s]["mom126"], -1, 1) +
                    cfg_.mom_252 * clip(mom[s]["mom252"], -1, 1)) / w;
        breadth += sign(mom[s]["mom63"]);
        ++count;
    }
    double corrSum = 0, pairs = 0;
    for (std::size_t a = 0; a < n; ++a)
        for (std::size_t b = a + 1; b < n; ++b)
            if (out[a].ready && out[b].ready) {
                corrSum += correlation(t, a, b, 126);
                ++pairs;
            }
    const std::size_t back = t >= 63 ? t - 63 : 0;
    const bool hasMacro = !macro_.values.empty();
    for (std::size_t s = 0; s < n; ++s) {
        AssetView& a = out[s];
        if (!a.ready) continue;
        // "side_" features are flipped for short signals, so a positive value
        // always means "agrees with the position".
        const double side = sign(a.signal);
        double peak = 0, avg = 0;
        for (std::size_t i = t - 251; i <= t; ++i) peak = std::max(peak, panel_.close[i][s]);
        for (std::size_t i = t - 199; i <= t; ++i) avg += panel_.close[i][s] / 200;
        auto& f = a.features;
        for (const auto& [name, z] : mom[s]) f["side_" + name] = side * z;
        f["strength"] = std::abs(a.signal);
        f["side_ma200"] = side * std::log(panel_.close[t][s] / avg) / (a.vol + 1e-9);
        f["side_breadth"] = side * breadth / count;
        f["vol21"] = stdev(t, s, 21) * std::sqrt(252.0);
        f["vol63"] = a.vol;
        f["vol_ratio"] = f["vol21"] / (stdev(t, s, 252) * std::sqrt(252.0) + 1e-9);
        f["below_high"] = panel_.close[t][s] / peak - 1;
        f["avg_corr"] = pairs > 0 ? corrSum / pairs : 0;
        f["credit"] = hasMacro ? macro_.at(t, "credit") : 0;
        f["credit_chg"] = hasMacro ? macro_.at(t, "credit") - macro_.at(back, "credit") : 0;
        f["curve"] = hasMacro ? macro_.at(t, "curve") : 0;
        f["vix"] = hasMacro ? macro_.at(t, "vix") : 0;
    }
    return out;
}

Decision Strategy::decide(std::size_t t, const ModelSet* models, double riskScale) const {
    const std::size_t n = panel_.assets();
    if (!std::isfinite(riskScale) || riskScale < 0 || riskScale > 1)
        throw std::invalid_argument("risk scale must be in [0,1]");
    Decision d;
    d.assets = view(t);
    d.pRegime = d.pTrend = d.predReturn = std::vector<double>(n, kNaN);
    d.weights.assign(n, 0.0);
    std::vector<double> w(n, 0.0);
    for (std::size_t s = 0; s < n; ++s) {
        const AssetView& a = d.assets[s];
        if (!a.ready || (a.signal < 0 && cfg_.allow_short == 0)) continue;
        double conviction = 1;
        if (models) {
            if (cfg_.use_trend != 0) {
                d.pTrend[s] = models->trend.predict(a.features);
                conviction *= clip(1 + cfg_.trend_gain * (d.pTrend[s] - 0.5), 0, 2);
            }
            if (cfg_.use_return != 0) {
                d.predReturn[s] = models->ret.predict(a.features);
                conviction *= clip(1 + cfg_.return_gain * d.predReturn[s], 0, 2);
            }
            if (cfg_.use_regime != 0) d.pRegime[s] = models->regime.predict(a.features);
        }
        w[s] = a.signal * conviction / a.vol;  // equal risk per unit of conviction
    }
    // Annualized volatility of a weight vector under shrunk correlations.
    std::vector<std::vector<double>> cov(n, std::vector<double>(n, 0.0));
    for (std::size_t a = 0; a < n; ++a)
        for (std::size_t b = a; b < n; ++b) {
            if (w[a] == 0 || w[b] == 0) continue;
            const double c = a == b ? 1 : (1 - cfg_.corr_shrink) * correlation(t, a, b, 126);
            cov[a][b] = cov[b][a] = c * d.assets[a].vol * d.assets[b].vol;
        }
    auto portfolioVol = [&](const std::vector<double>& x) {
        double v = 0;
        for (std::size_t a = 0; a < n; ++a)
            for (std::size_t b = 0; b < n; ++b) v += x[a] * x[b] * cov[a][b];
        return std::sqrt(std::max(0.0, v));
    };
    const double raw = portfolioVol(w);
    if (raw <= 0) return d;
    // Weak signals shouldn't be levered back up to full risk, so scale the
    // target by how strong the average signal is.
    double strength = 0, active = 0;
    for (const auto& a : d.assets)
        if (a.ready) {
            strength += std::abs(a.signal);
            ++active;
        }
    const double scale = cfg_.vol_target * std::min(1.0, 1.5 * strength / active) / raw;
    double gross = 0;
    for (double& x : w) {
        x = clip(x * scale, -cfg_.max_weight, cfg_.max_weight);
        gross += std::abs(x);
    }
    // Risk cuts come last. Applied any earlier, vol targeting or the gross cap
    // could cancel them out.
    for (std::size_t s = 0; s < n; ++s) {
        if (gross > cfg_.max_gross) w[s] *= cfg_.max_gross / gross;
        if (!std::isnan(d.pRegime[s])) w[s] *= 1 - cfg_.regime_cut * d.pRegime[s];
        w[s] *= riskScale;
    }
    d.weights = w;
    d.forecastVol = portfolioVol(w);
    return d;
}

std::vector<long long> ordersFor(const std::vector<double>& weights, const std::vector<long long>& shares,
                                 const std::vector<double>& prices, double equity, const Config& c) {
    if (weights.size() != shares.size() || weights.size() != prices.size() || !std::isfinite(equity))
        throw std::invalid_argument("invalid order inputs");
    std::vector<long long> orders(weights.size(), 0), deltas(weights.size(), 0);
    const double capital = std::max(0.0, equity);
    double gross = 0;
    for (std::size_t s = 0; s < weights.size(); ++s) {
        if (!std::isfinite(weights[s])) throw std::invalid_argument("non-finite target weight");
        if (!(prices[s] > 0) || !std::isfinite(prices[s])) {
            if (shares[s] != 0) throw std::invalid_argument("held position has no valid mark");
            continue;
        }
        const double raw = weights[s] * capital / prices[s];
        const long double limit = std::ldexp(1.0L, std::numeric_limits<long long>::digits);
        if (!std::isfinite(raw) || raw >= limit || raw <= -limit) throw std::overflow_error("target shares overflow");
        const auto target = static_cast<long long>(raw);
        if ((shares[s] > 0 && target < std::numeric_limits<long long>::min() + shares[s]) ||
            (shares[s] < 0 && target > std::numeric_limits<long long>::max() + shares[s]))
            throw std::overflow_error("order shares overflow");
        const long long delta = target - shares[s];
        deltas[s] = delta;
        const double held = static_cast<double>(shares[s]) * prices[s];
        const bool closing = target == 0 && shares[s] != 0;
        const bool flip = (target < 0 && shares[s] > 0) || (target > 0 && shares[s] < 0);
        const bool overCap = std::abs(held) > c.max_weight * capital || (c.allow_short == 0 && shares[s] < 0);
        if (closing || flip || overCap || std::abs(static_cast<double>(delta)) * prices[s] > c.trade_band * capital) orders[s] = delta;
        gross += std::abs(static_cast<double>(shares[s] + orders[s]) * prices[s]);
    }
    // A no-trade band is a cost optimization, never permission to breach gross risk.
    if (gross > c.max_gross * capital) return deltas;
    return orders;
}

}  // namespace quant
