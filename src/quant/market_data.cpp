#include "quant/market_data.h"

#include <algorithm>
#include <fstream>
#include <map>
#include <set>
#include <stdexcept>

namespace quant {

std::vector<std::string> splitCsv(const std::string& line) {
    std::vector<std::string> out(1);
    for (char c : line) {
        if (c == ',') out.emplace_back();
        else if (c != '\r') out.back() += c;
    }
    return out;
}

bool validDate(const std::string& s) {
    if (s.size() != 10 || s[4] != '-' || s[7] != '-') return false;
    for (std::size_t i = 0; i < s.size(); ++i)
        if (i != 4 && i != 7 && (s[i] < '0' || s[i] > '9')) return false;
    const int y = std::stoi(s.substr(0, 4)), m = std::stoi(s.substr(5, 2)), d = std::stoi(s.substr(8, 2));
    const int days[] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    if (y < 1 || m < 1 || m > 12 || d < 1) return false;
    const bool leap = y % 4 == 0 && (y % 100 != 0 || y % 400 == 0);
    return d <= days[m - 1] + (m == 2 && leap ? 1 : 0);
}

double finiteNumber(const std::string& s) {
    std::size_t used = 0;
    const double v = std::stod(s, &used);
    if (used != s.size() || !std::isfinite(v)) throw std::invalid_argument("invalid number: " + s);
    return v;
}

static std::ifstream openFile(const std::string& path) {
    std::ifstream in(path);
    if (!in) throw std::runtime_error("cannot open " + path);
    return in;
}

Panel Panel::truncated(std::size_t n) const {
    if (n > days()) throw std::out_of_range("cannot extend a panel by truncation");
    Panel p = *this;
    p.dates.resize(n);
    p.open.resize(n);
    p.close.resize(n);
    return p;
}

Panel loadBars(const std::string& path) {
    auto in = openFile(path);
    std::string line;
    std::getline(in, line);
    if (splitCsv(line) != std::vector<std::string>{"date", "symbol", "open", "high", "low", "close", "volume"})
        throw std::runtime_error(path + ": expected header date,symbol,open,high,low,close,volume");

    std::map<std::string, std::map<std::string, std::pair<double, double>>> rows;
    std::set<std::string> symbols;
    while (std::getline(in, line)) {
        if (line.empty()) continue;
        const auto f = splitCsv(line);
        if (f.size() != 7 || !validDate(f[0]) || f[1].empty()) throw std::runtime_error(path + ": bad row: " + line);
        const double o = finiteNumber(f[2]), c = finiteNumber(f[5]);
        if (!(o > 0) || !(c > 0)) throw std::runtime_error(path + ": non-positive price: " + line);
        if (!rows[f[0]].emplace(f[1], std::make_pair(o, c)).second)
            throw std::runtime_error(path + ": duplicate row: " + line);
        symbols.insert(f[1]);
    }
    if (rows.empty()) throw std::runtime_error(path + ": no data");

    Panel p;
    p.symbols.assign(symbols.begin(), symbols.end());
    p.firstBar.assign(p.assets(), rows.size());
    std::vector<double> last(p.assets(), kNaN);
    for (const auto& [date, bars] : rows) {
        std::vector<double> open(p.assets(), kNaN);
        for (std::size_t s = 0; s < p.assets(); ++s) {
            const auto it = bars.find(p.symbols[s]);
            if (it == bars.end()) continue;
            open[s] = it->second.first;
            last[s] = it->second.second;
            p.firstBar[s] = std::min(p.firstBar[s], p.dates.size());
        }
        p.dates.push_back(date);
        p.open.push_back(open);
        p.close.push_back(last);
    }
    return p;
}

double Macro::at(std::size_t t, const std::string& name) const {
    for (std::size_t i = 0; i < names.size(); ++i)
        if (names[i] == name) return values[t][i];
    return 0;
}

Macro loadMacro(const std::string& path, const Panel& panel, int lagDays) {
    Macro m;
    if (path.empty()) return m;
    if (lagDays < 0) throw std::invalid_argument("macro lag must be >= 0");
    auto in = openFile(path);
    std::string line;
    std::getline(in, line);
    auto header = splitCsv(line);
    if (header.size() < 2 || header[0] != "date") throw std::runtime_error(path + ": expected date and macro columns");
    m.names.assign(header.begin() + 1, header.end());
    if (std::set<std::string>(m.names.begin(), m.names.end()).size() != m.names.size() ||
        std::find(m.names.begin(), m.names.end(), "") != m.names.end()) throw std::runtime_error(path + ": invalid macro names");

    std::map<std::string, std::vector<double>> rows;
    while (std::getline(in, line)) {
        if (line.empty()) continue;
        const auto f = splitCsv(line);
        if (f.size() != header.size() || !validDate(f[0])) throw std::runtime_error(path + ": bad row: " + line);
        std::vector<double> v;
        for (std::size_t i = 1; i < f.size(); ++i) v.push_back(f[i].empty() ? kNaN : finiteNumber(f[i]));
        if (!rows.emplace(f[0], v).second) throw std::runtime_error(path + ": duplicate macro date");
    }
    std::vector<double> current(m.names.size(), 0.0);
    auto it = rows.begin();
    for (std::size_t t = 0; t < panel.days(); ++t) {
        if (t >= static_cast<std::size_t>(lagDays)) {
            const std::string& cutoff = panel.dates[t - static_cast<std::size_t>(lagDays)];
            for (; it != rows.end() && it->first <= cutoff; ++it)
                for (std::size_t i = 0; i < current.size(); ++i)
                    if (!std::isnan(it->second[i])) current[i] = it->second[i];
        }
        m.values.push_back(current);
    }
    return m;
}

}  // namespace quant
