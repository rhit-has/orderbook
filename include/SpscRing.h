#pragma once

#include <atomic>
#include <cstddef>
#include <stdexcept>
#include <vector>

namespace orderbook {

// Lock-free queue for exactly one producer thread and one consumer thread.
// Capacity must be a power of two.
//
// Memory ordering: the producer writes the slot, then publishes it with a
// release store to tail_. The consumer's acquire load of tail_ therefore sees
// the slot's contents. head_ works the same way in the other direction.
// Each side keeps a cached copy of the other's index and only re-reads the
// shared one when it looks full or empty, which avoids most cache-line traffic.
template <class T>
class SpscRing {
public:
    explicit SpscRing(std::size_t capacity) : buffer_(capacity), mask_(capacity - 1) {
        if (capacity == 0 || (capacity & mask_) != 0)
            throw std::invalid_argument("capacity must be a power of two");
    }

    bool tryPush(const T& value) {
        const std::size_t tail = tail_.load(std::memory_order_relaxed);
        if (tail - cachedHead_ == buffer_.size()) {
            cachedHead_ = head_.load(std::memory_order_acquire);
            if (tail - cachedHead_ == buffer_.size()) return false;
        }
        buffer_[tail & mask_] = value;
        tail_.store(tail + 1, std::memory_order_release);
        return true;
    }

    bool tryPop(T& out) {
        const std::size_t head = head_.load(std::memory_order_relaxed);
        if (head == cachedTail_) {
            cachedTail_ = tail_.load(std::memory_order_acquire);
            if (head == cachedTail_) return false;
        }
        out = buffer_[head & mask_];
        head_.store(head + 1, std::memory_order_release);
        return true;
    }

private:
    std::vector<T> buffer_;
    std::size_t mask_;
    // Separate cache lines so the two threads don't falsely share.
    alignas(64) std::atomic<std::size_t> head_{0};
    std::size_t cachedTail_ = 0;
    alignas(64) std::atomic<std::size_t> tail_{0};
    std::size_t cachedHead_ = 0;
};

}  // namespace orderbook
