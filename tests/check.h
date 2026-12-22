#pragma once
#include <iostream>

// Never compiled out, so tests still check everything in Release builds.
inline int failures = 0;
#define CHECK(cond)                                                                    \
    do {                                                                               \
        if (!(cond)) {                                                                 \
            std::cerr << __FILE__ << ":" << __LINE__ << ": CHECK failed: " #cond "\n"; \
            ++failures;                                                                \
        }                                                                              \
    } while (0)
inline int report(const char* name) {
    std::cout << name << (failures ? ": FAILED\n" : ": all checks passed\n");
    return failures ? 1 : 0;
}
