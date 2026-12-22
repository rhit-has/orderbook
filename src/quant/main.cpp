// Command-line entry point. Python scripts and the paper trader call this, so
// every trading decision is made by the same C++ code.
#include <cstdio>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <map>
#include <random>
#include <stdexcept>

#include "FlatOrderBook.h"
#include "quant/backtest.h"

using namespace quant;

static const char* kUsage = R"(usage: qt <command> [options]
  features   --bars F [--macro F] --out F [--every N]      write model features
  backtest   --bars F [--macro F] [--models D] --out F     run a backtest
             [--start YYYY-MM-DD] [--log F]
  signal     --bars F [--macro F] [--models D] --out F     orders for the next open
             --equity X [--drawdown X] [--positions F]
  risk       --drawdown X                                  report halt or active before planning
  predict    --model F --rows F                            score rows (used by tests)
  execution  [--shares N] [--trials N]                     all-at-once vs TWAP on the order book
common: [--config F] [--set key=value ...]
)";

struct Args {
    std::map<std::string, std::string> values;
    std::vector<std::string> sets;
    std::string get(const std::string& k, const std::string& fallback = "") const {
        const auto it = values.find(k);
        return it == values.end() ? fallback : it->second;
    }
    std::string need(const std::string& k) const {
        if (!values.count(k)) throw std::invalid_argument("missing --" + k);
        return values.at(k);
    }
};

static std::ofstream create(const std::string& path) {
    std::ofstream f(path);
    if (!f) throw std::runtime_error("cannot write " + path);
    f << std::setprecision(17);
    return f;
}

static void features(const Panel& p, const Macro& m, const Config& c, const Args& a) {
    const Strategy strategy(p, m, c);
    auto out = create(a.need("out"));
    const auto every = static_cast<std::size_t>(std::max(1, std::stoi(a.get("every", "1"))));
    bool header = false;
    for (std::size_t t = 0; t < p.days(); t += every) {
        const auto views = strategy.view(t);
        for (std::size_t s = 0; s < p.assets(); ++s) {
            if (!views[s].ready || views[s].signal == 0) continue;
            if (!header) {
                out << "date,symbol,signal,vol";
                for (const auto& f : views[s].features) out << ',' << f.first;
                out << '\n';
                header = true;
            }
            out << p.dates[t] << ',' << p.symbols[s] << ',' << views[s].signal << ',' << views[s].vol;
            for (const auto& f : views[s].features) out << ',' << f.second;
            out << '\n';
        }
    }
    if (!header) throw std::runtime_error("not enough history: each asset needs 253 days");
}

static void backtest(const Panel& p, const Macro& m, const Config& c, const Args& a) {
    std::ofstream log;
    if (!a.get("log").empty()) log = create(a.get("log"));
    const auto days = runBacktest(p, m, ModelSchedule::load(a.get("models")), c, a.get("start"), log.is_open() ? &log : nullptr);
    if (days.empty()) throw std::runtime_error("no trading days on or after --start");
    auto out = create(a.need("out"));
    out << "date,equity,ret,gross,turnover,cost,drawdown,forecast_vol\n";
    for (const auto& d : days)
        out << d.date << ',' << d.equity << ',' << d.ret << ',' << d.gross << ',' << d.turnover << ',' << d.cost << ','
            << d.drawdown << ',' << d.forecastVol << '\n';
    const Summary s = summarize(days);
    std::printf("%s to %s  CAGR %.2f%%  vol %.2f%%  Sharpe %.2f  max drawdown %.1f%%  turnover %.1fx/yr  costs $%.0f\n",
                days.front().date.c_str(), days.back().date.c_str(), 100 * s.cagr, 100 * s.vol, s.sharpe,
                100 * s.maxDrawdown, s.annualTurnover, s.totalCost);
}

static void signal(const Panel& p, const Macro& m, const Config& c, const Args& a) {
    const double equity = finiteNumber(a.need("equity"));
    if (!(equity > 0)) throw std::invalid_argument("--equity must be positive");
    std::vector<long long> shares(p.assets(), 0);
    if (!a.get("positions").empty()) {
        std::ifstream in(a.get("positions"));
        if (!in) throw std::runtime_error("cannot open positions file");
        std::string line;
        std::getline(in, line);
        if (splitCsv(line) != std::vector<std::string>{"symbol", "shares"}) throw std::invalid_argument("bad positions header");
        std::map<std::string, bool> seen;
        while (std::getline(in, line)) {
            const auto f = splitCsv(line);
            if (f.size() != 2 || !seen.emplace(f[0], true).second) throw std::invalid_argument("bad or duplicate position");
            const auto it = std::find(p.symbols.begin(), p.symbols.end(), f[0]);
            if (it == p.symbols.end()) throw std::invalid_argument("position outside strategy universe: " + f[0]);
            std::size_t used = 0;
            const auto qty = std::stoll(f[1], &used);
            if (used != f[1].size()) throw std::invalid_argument("invalid whole-share position");
            shares[static_cast<std::size_t>(it - p.symbols.begin())] = qty;
        }
    }
    const std::size_t t = p.days() - 1;
    const auto models = ModelSchedule::load(a.get("models"));
    if (!models.empty() && !models.on(p.dates[t])) throw std::invalid_argument("no model available for signal date");
    const double dd = finiteNumber(a.get("drawdown", "0"));
    if (dd < 0) throw std::invalid_argument("drawdown cannot be negative");
    const Decision d = Strategy(p, m, c).decide(t, models.on(p.dates[t]), drawdownScale(dd, c));
    const auto orders = ordersFor(d.weights, shares, p.close[t], equity, c);
    auto out = create(a.need("out"));
    out << "date,symbol,signal,p_high_vol,p_trend,pred_return,weight,price,shares,order\n";
    for (std::size_t s = 0; s < p.assets(); ++s)
        out << p.dates[t] << ',' << p.symbols[s] << ',' << d.assets[s].signal << ',' << d.pRegime[s] << ',' << d.pTrend[s]
            << ',' << d.predReturn[s] << ',' << d.weights[s] << ',' << p.close[t][s] << ',' << shares[s] << ',' << orders[s] << '\n';
}

static void predict(const Args& a) {
    const Model model = Model::load(a.need("model"));
    std::ifstream in(a.need("rows"));
    if (!in) throw std::runtime_error("cannot open prediction rows");
    std::string line;
    std::cout << std::setprecision(17);
    while (std::getline(in, line)) {
        std::vector<double> row;
        for (const auto& f : splitCsv(line)) row.push_back(finiteNumber(f));
        if (row.size() != model.features().size()) throw std::runtime_error("row has the wrong number of columns");
        std::cout << model.predict(row) << '\n';
    }
}

// Buys N shares two ways in the matching engine: one order that sweeps the
// book, or 10 slices with time between them for sellers to come back. The
// market's depth, refill and noise are made up, so read this as a
// demonstration of the trade-off, not a cost estimate for a real stock.
static void execution(const Args& a) {
    using namespace orderbook;
    const long total = std::stol(a.get("shares", "20000"));
    const int trials = std::stoi(a.get("trials", "2000"));
    if (total < 10 || trials < 2) throw std::invalid_argument("need at least 10 shares and 2 trials");
    std::printf("Buying %ld shares, %d simulated markets\n%-12s %14s %18s\n", total, trials, "method", "avg cost (bps)", "std dev (bps)");
    for (const int slices : {1, 10}) {
        std::mt19937_64 rng(11);
        std::normal_distribution<double> noise(0, 1.5);  // cents per interval
        double sum = 0, sq = 0;
        for (int k = 0; k < trials; ++k) {
            double mid = 10000, paid = 0;
            long filled = 0;
            for (int i = 0; i < 10; ++i) {
                if (i < slices) {
                    FlatOrderBook book(9000, 11000, 512);
                    for (Price lvl = 1; lvl <= 400; ++lvl)
                        book.addLimitOrder(static_cast<uint64_t>(lvl), Side::Sell, std::lround(mid) + lvl, 300 + rng() % 400, [](const Trade&) {});
                    const long want = (i == slices - 1) ? total - filled : total / slices;
                    long got = 0;
                    book.addLimitOrder(1000, Side::Buy, 11000, static_cast<uint64_t>(want), [&](const Trade& t) {
                        paid += static_cast<double>(t.price) * static_cast<double>(t.quantity);
                        got += static_cast<long>(t.quantity);
                    });
                    if (got < want) throw std::runtime_error("order is larger than the simulated book");
                    filled += got;
                }
                mid += noise(rng);
            }
            const double bps = (paid / static_cast<double>(total) / 10000 - 1) * 1e4;
            sum += bps;
            sq += bps * bps;
        }
        const double mean = sum / trials;
        std::printf("%-12s %14.2f %18.2f\n", slices == 1 ? "all at once" : "TWAP x10", mean, std::sqrt(std::max(0.0, sq / trials - mean * mean)));
    }
}

int main(int argc, char** argv) try {
    if (argc < 2) {
        std::cerr << kUsage;
        return 2;
    }
    const std::string cmd = argv[1];
    const std::map<std::string, std::vector<std::string>> options{
        {"features", {"bars", "macro", "out", "every", "config", "set"}},
        {"backtest", {"bars", "macro", "out", "models", "start", "log", "config", "set"}},
        {"signal", {"bars", "macro", "out", "models", "equity", "drawdown", "positions", "config", "set"}},
        {"risk", {"drawdown", "config", "set"}},
        {"predict", {"model", "rows"}}, {"execution", {"shares", "trials"}}};
    if (!options.count(cmd)) throw std::invalid_argument("unknown command " + cmd);
    Args a;
    for (int i = 2; i < argc; i += 2) {
        const std::string k = argv[i];
        if (k.rfind("--", 0) != 0 || i + 1 >= argc) throw std::invalid_argument("bad option " + k);
        const auto& allowed = options.at(cmd);
        if (std::find(allowed.begin(), allowed.end(), k.substr(2)) == allowed.end()) throw std::invalid_argument("unknown option " + k);
        if (k == "--set") a.sets.push_back(argv[i + 1]);
        else if (!a.values.emplace(k.substr(2), argv[i + 1]).second) throw std::invalid_argument("duplicate option " + k);
    }
    if (cmd == "predict") return predict(a), 0;
    if (cmd == "execution") return execution(a), 0;
    Config c = a.get("config").empty() ? Config{} : Config::load(a.get("config"));
    for (const auto& kv : a.sets) {
        const auto eq = kv.find('=');
        if (eq == std::string::npos) throw std::invalid_argument("--set needs key=value");
        c.set(kv.substr(0, eq), kv.substr(eq + 1));
    }
    c.check();
    if (cmd == "risk") {
        const double dd = finiteNumber(a.need("drawdown"));
        if (dd < 0 || dd > 1) throw std::invalid_argument("drawdown must be in [0,1]");
        std::cout << (drawdownScale(dd, c) <= 0 ? "halt" : "active") << '\n';
        return 0;
    }
    if (!a.get("start").empty() && !validDate(a.get("start"))) throw std::invalid_argument("invalid start date");
    const Panel p = loadBars(a.need("bars"));
    const Macro m = loadMacro(a.get("macro"), p, static_cast<int>(c.macro_lag));
    if (cmd == "features") features(p, m, c, a);
    else if (cmd == "backtest") backtest(p, m, c, a);
    else signal(p, m, c, a);
    return 0;
} catch (const std::exception& e) {
    std::cerr << "error: " << e.what() << '\n';
    return 1;
}
