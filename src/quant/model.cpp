#include "quant/model.h"
#include "quant/market_data.h"

#include <cmath>
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <set>

namespace quant {

Model Model::load(const std::string& path) {
    std::ifstream in(path);
    if (!in) throw std::runtime_error("cannot open model " + path);
    auto fail = [&](const std::string& why) { return std::runtime_error(path + ": " + why); };
    auto expect = [&](const std::string& word) {
        std::string got;
        if (!(in >> got) || got != word) throw fail("expected '" + word + "', got '" + got + "'");
    };
    Model m;
    std::string type, link;
    std::size_t n = 0;
    expect("type");
    in >> type;
    expect("link");
    in >> link;
    if (link != "identity" && link != "logistic") throw fail("unknown link");
    m.logistic_ = link == "logistic";
    expect("features");
    in >> n;
    if (!in || n == 0 || n > 10000) throw fail("bad feature count");
    m.features_.resize(n);
    for (auto& f : m.features_) in >> f;
    if (std::set<std::string>(m.features_.begin(), m.features_.end()).size() != n) throw fail("duplicate features");
    expect("intercept");
    in >> m.intercept_;
    if (type == "linear") {
        expect("coef");
        m.coef_.resize(n);
        for (auto& c : m.coef_) in >> c;
    } else if (type == "trees") {
        std::size_t trees = 0;
        expect("trees");
        in >> trees;
        if (!in || trees > 100000) throw fail("bad tree count");
        for (std::size_t t = 0; t < trees; ++t) {
            std::size_t nodes = 0;
            expect("nodes");
            in >> nodes;
            if (!in || nodes == 0 || nodes > 1000000) throw fail("bad node count");
            std::vector<Node> tree(nodes);
            for (std::size_t i = 0; i < nodes; ++i) {
                Node& d = tree[i];
                in >> d.feature >> d.threshold >> d.left >> d.right >> d.value;
                const int self = static_cast<int>(i), end = static_cast<int>(nodes);
                if (!in || !std::isfinite(d.threshold) || !std::isfinite(d.value)) throw fail("invalid node");
                if (d.feature < -1 || d.feature >= static_cast<int>(n)) throw fail("bad feature index");
                // Children always come later, which also rules out cycles.
                if (d.feature >= 0 && (d.left <= self || d.right <= self || d.left >= end || d.right >= end))
                    throw fail("bad tree structure");
            }
            m.trees_.push_back(std::move(tree));
        }
    } else {
        throw fail("unknown model type '" + type + "'");
    }
    if (!in || !std::isfinite(m.intercept_)) throw fail("invalid or truncated model");
    for (double c : m.coef_) if (!std::isfinite(c)) throw fail("invalid coefficient");
    std::string extra;
    if (in >> extra) throw fail("unexpected trailing data");
    return m;
}

double Model::predict(const std::vector<double>& row) const {
    if (row.size() != features_.size()) throw std::invalid_argument("wrong number of model features");
    for (double x : row) if (!std::isfinite(x)) throw std::invalid_argument("non-finite model feature");
    double y = intercept_;
    for (std::size_t i = 0; i < coef_.size(); ++i) y += coef_[i] * row[i];
    for (const auto& tree : trees_) {
        std::size_t i = 0;
        while (tree[i].feature >= 0) {
            // scikit-learn compares float32 features with float64 thresholds;
            // doing the same keeps the two implementations identical.
            const auto x = static_cast<double>(static_cast<float>(row[static_cast<std::size_t>(tree[i].feature)]));
            i = static_cast<std::size_t>(x <= tree[i].threshold ? tree[i].left : tree[i].right);
        }
        y += tree[i].value;
    }
    if (!std::isfinite(y)) throw std::overflow_error("non-finite model prediction");
    return logistic_ ? 1.0 / (1.0 + std::exp(-y)) : y;
}

double Model::predict(const std::map<std::string, double>& features) const {
    std::vector<double> row;
    row.reserve(features_.size());
    for (const auto& f : features_) row.push_back(features.at(f));
    return predict(row);
}

ModelSchedule ModelSchedule::load(const std::string& dir) {
    ModelSchedule s;
    if (dir.empty()) return s;
    for (const auto& e : std::filesystem::directory_iterator(dir)) {
        if (!e.is_directory()) continue;
        if (!validDate(e.path().filename().string())) throw std::runtime_error("invalid model schedule date: " + e.path().string());
        const std::string base = e.path().string();
        s.sets_[e.path().filename().string()] = {Model::load(base + "/regime.model"), Model::load(base + "/trend.model"),
                                                 Model::load(base + "/return.model")};
    }
    if (s.sets_.empty()) throw std::runtime_error("no models in " + dir);
    return s;
}

const ModelSet* ModelSchedule::on(const std::string& date) const {
    auto it = sets_.upper_bound(date);
    return it == sets_.begin() ? nullptr : &std::prev(it)->second;
}

}  // namespace quant
