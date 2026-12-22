#include <cmath>
#include <cstdio>
#include <fstream>
#include <random>
#include <sstream>

#include "check.h"
#include "quant/backtest.h"

using namespace quant;

static bool near(double a, double b, double tol = 1e-9) { return std::abs(a - b) <= tol; }

// Random prices with a constant drift, so the test controls whether a trend exists.
static Panel makePanel(unsigned seed, std::size_t days, std::size_t assets, double drift = 0) {
    std::mt19937_64 rng(seed);
    std::normal_distribution<double> z(0, 0.01);
    Panel p;
    std::vector<double> px(assets, 100);
    for (std::size_t s = 0; s < assets; ++s) p.symbols.push_back("S" + std::to_string(s));
    p.firstBar.assign(assets, 0);
    for (std::size_t t = 0; t < days; ++t) {
        char buf[32];
        std::snprintf(buf, sizeof buf, "%04d-%02d-%02d", static_cast<int>(2000 + t / 336) % 10000, static_cast<int>(t / 28 % 12) + 1, static_cast<int>(t % 28) + 1);
        p.dates.push_back(buf);
        p.open.push_back(px);
        for (double& x : px) x *= std::exp(drift + z(rng));
        p.close.push_back(px);
    }
    return p;
}

void testDecisionsIgnoreTheFuture() {
    const Panel full = makePanel(1, 700, 4);
    const Strategy all(full, {}, {});
    for (std::size_t t : {260u, 400u, 555u}) {
        const Panel cut = full.truncated(t + 1);
        const auto a = all.decide(t, nullptr, 1), b = Strategy(cut, {}, {}).decide(t, nullptr, 1);
        CHECK(a.weights == b.weights);
        CHECK(a.assets[0].features == b.assets[0].features);
    }
}

void testBacktestIsRepeatableAndPrefixStable() {
    const Panel p = makePanel(2, 800, 3);
    std::ostringstream l1, l2;
    const auto a = runBacktest(p, {}, {}, {}, "", &l1), b = runBacktest(p, {}, {}, {}, "", &l2);
    CHECK(l1.str() == l2.str());
    const auto cut = runBacktest(p.truncated(600), {}, {}, {}, "", nullptr);
    bool same = cut.size() == 600 && a.size() == b.size();
    for (std::size_t i = 0; same && i < cut.size(); ++i) same = cut[i].equity == a[i].equity;
    CHECK(same);
}

// Pure noise has no trend to find. A clearly positive average here would mean
// the backtester is leaking future information.
void testNoProfitOnRandomWalks() {
    Config c;
    c.slippage_bps = c.borrow_rate = c.margin_rate = 0;
    double sum = 0;
    const int runs = 30;
    for (int i = 0; i < runs; ++i) sum += summarize(runBacktest(makePanel(100 + static_cast<unsigned>(i), 1500, 4), {}, {}, c, "", nullptr)).sharpe;
    // Each run's Sharpe has a standard error near 0.45, so the mean's is ~0.08.
    std::cout << "mean Sharpe on random walks: " << sum / runs << '\n';
    CHECK(std::abs(sum / runs) < 0.3);
}

void testFindsARealTrend() {
    CHECK(summarize(runBacktest(makePanel(3, 1500, 4, 0.001), {}, {}, {}, "", nullptr)).sharpe > 1);
}

void testCostsAndFillsAddUp() {
    // One asset, checked by hand: equity change = shares * price moves - fees.
    Panel p = makePanel(4, 300, 1, 0.002);
    Config c;
    c.borrow_rate = c.margin_rate = 0;
    std::ostringstream log;
    const auto days = runBacktest(p, {}, {}, c, "", &log);
    std::istringstream in(log.str());
    std::string line;
    std::getline(in, line);
    double cash = c.initial_cash;
    long long shares = 0, order = 0;
    std::size_t t = kWarmup - 1;
    bool ok = true;
    while (std::getline(in, line)) {
        const auto f = splitCsv(line);
        const double notional = static_cast<double>(order) * p.open[t][0];
        cash -= notional + std::abs(notional) * c.slippage_bps / 1e4;
        shares += order;
        ok = ok && shares == std::stoll(f[9]) && near(cash + static_cast<double>(shares) * p.close[t][0], days[t].equity, 1e-6);
        order = std::stoll(f[10]);
        ++t;
    }
    CHECK(ok && t == 300 && shares != 0);
}

void testRiskLimits() {
    Config c;
    c.vol_target = 5;  // absurd, so the caps must bind
    const Panel p = makePanel(5, 600, 6, 0.001);
    const auto d = Strategy(p, {}, c).decide(599, nullptr, 1);
    double gross = 0;
    for (double w : d.weights) {
        CHECK(std::abs(w) <= c.max_weight + 1e-12);
        gross += std::abs(w);
    }
    CHECK(gross <= c.max_gross + 1e-9);
    CHECK(near(drawdownScale(0.05, c), 1) && near(drawdownScale(0.15, c), 0.5) && near(drawdownScale(0.4, c), 0));
    for (double w : Strategy(p, {}, c).decide(599, nullptr, 0).weights) CHECK(w == 0);

    // A half-size risk scale must halve every position, even when caps bind.
    const auto half = Strategy(p, {}, c).decide(599, nullptr, 0.5);
    for (std::size_t s = 0; s < 6; ++s) CHECK(near(half.weights[s], 0.5 * d.weights[s]));

    // A crash must trigger the hard stop and leave the account flat next day.
    Panel crash = makePanel(6, 420, 2, 0.002);
    for (std::size_t t = 400; t < 420; ++t)
        for (std::size_t s = 0; s < 2; ++s) crash.open[t][s] *= 0.4, crash.close[t][s] *= 0.4;
    Config lim;
    lim.vol_target = 0.2;
    const auto days = runBacktest(crash, {}, {}, lim, "", nullptr);
    CHECK(days[400].drawdown > lim.dd_hard);
    CHECK(days[401].gross == 0);
}

void testOrders() {
    Config c;
    const auto o = ordersFor({0.10, 0.101, 0, -0.2}, {0, 100, 3, 50}, {100, 100, 1, 100}, 100000, c);
    CHECK(o[0] == 100);   // open
    CHECK(o[1] == 0);     // inside the band, leave alone
    CHECK(o[2] == -3);    // always finish closing, however small
    CHECK(o[3] == -250);  // flip long to short
}

void testLoaders() {
    const std::string bars = "test_bars.csv", macro = "test_macro.csv";
    std::ofstream(bars) << "date,symbol,open,high,low,close,volume\n2020-01-01,A,1,1,1,1,0\n2020-01-02,B,5,5,5,5,0\n"
                           "2020-01-03,A,2,2,2,2,0\n2020-01-03,B,6,6,6,6,0\n2020-01-06,A,3,3,3,3,0\n";
    std::ofstream(macro) << "date,credit\n2020-01-01,1.5\n2020-01-02,\n2020-01-03,2.5\n";
    const Panel p = loadBars(bars);
    CHECK(p.days() == 4 && p.firstBar[1] == 1);
    CHECK(p.close[1][0] == 1 && std::isnan(p.open[1][0]));  // carried forward, not tradable
    const Macro m = loadMacro(macro, p, 1);
    CHECK(m.at(0, "credit") == 0);    // nothing published yet
    CHECK(m.at(2, "credit") == 1.5);  // Jan 3's value is not visible on Jan 3
    CHECK(m.at(3, "credit") == 2.5);
    std::remove(bars.c_str());
    std::remove(macro.c_str());
    bool threw = false;
    try { Config().set("vol_targt", "1"); } catch (const std::invalid_argument&) { threw = true; }
    CHECK(threw);
}

void testRiskBandAndStaleBars() {
    Config c;
    c.max_weight = 0.35; c.max_gross = 0.60;
    // A small reduction must still occur if the existing position is over its cap.
    auto a = ordersFor({0.35}, {351}, {100}, 100000, c);
    CHECK(a[0] < 0);
    // Each position fits individually but total gross is above the limit.
    a = ordersFor({0.30, 0.30}, {305, 305}, {100, 100}, 100000, c);
    CHECK(a[0] == -5 && a[1] == -5);
    a = ordersFor({-0.001}, {1}, {100}, 100000, c);
    CHECK(a[0] <= -1);
    Panel p = makePanel(9, 300, 2);
    p.open.back()[0] = kNaN;
    p.close.back()[0] = p.close[p.days() - 2][0];
    const auto d = Strategy(p, {}, c).decide(p.days() - 1, nullptr, 1);
    CHECK(!d.assets[0].ready && d.weights[0] == 0 && d.assets[1].ready);
    for (const auto& key : {"corr_shrink", "regime_cut", "allow_short", "macro_lag", "commission_bps"}) {
        Config bad;
        bad.set(key, "-1");
        bool threw = false;
        try { bad.check(); } catch (const std::invalid_argument&) { threw = true; }
        CHECK(threw);
    }
    CHECK(validDate("2024-02-29") && !validDate("2023-02-29") && !validDate("2024-13-01"));
    bool threw = false;
    try { finiteNumber("12junk"); } catch (const std::invalid_argument&) { threw = true; }
    CHECK(threw);
    threw = false;
    try { ordersFor({1e100}, {0}, {1}, 1e100, c); } catch (const std::overflow_error&) { threw = true; }
    CHECK(threw);
}

int main() {
    testRiskBandAndStaleBars();
    testDecisionsIgnoreTheFuture();
    testBacktestIsRepeatableAndPrefixStable();
    testNoProfitOnRandomWalks();
    testFindsARealTrend();
    testCostsAndFillsAddUp();
    testRiskLimits();
    testOrders();
    testLoaders();
    return report("quant engine");
}
