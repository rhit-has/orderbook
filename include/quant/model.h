#pragma once

#include <iosfwd>
#include <map>
#include <string>
#include <vector>

namespace quant {

// A model trained in Python (research/train.py) and evaluated here. Supports
// linear models and gradient-boosted trees, each with an identity or logistic
// output. Plain text, so a model diff is readable in git.
class Model {
public:
    static Model load(const std::string& path);
    // Row must hold every feature in features(), in that order.
    double predict(const std::vector<double>& row) const;
    double predict(const std::map<std::string, double>& features) const;
    const std::vector<std::string>& features() const { return features_; }

private:
    struct Node {
        int feature;  // -1 for a leaf
        double threshold;
        int left, right;
        double value;
    };
    std::vector<std::string> features_;
    bool logistic_ = false;
    double intercept_ = 0;
    std::vector<double> coef_;
    std::vector<std::vector<Node>> trees_;
};

struct ModelSet {
    Model regime, trend, ret;
};

// Models by the date they become usable: <dir>/<YYYY-MM-DD>/{regime,trend,return}.model
// A backtest on date d uses the newest set dated on or before d, so it never
// uses a model trained on data from its own future.
class ModelSchedule {
public:
    static ModelSchedule load(const std::string& dir);  // "" gives an empty schedule
    const ModelSet* on(const std::string& date) const;  // nullptr before the first set
    bool empty() const { return sets_.empty(); }

private:
    std::map<std::string, ModelSet> sets_;
};

}  // namespace quant
