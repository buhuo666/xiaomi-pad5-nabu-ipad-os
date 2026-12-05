// SPDX-License-Identifier: MIT
// The Turnip device lives for the frontend lifetime. Its generation accessor
// reads the existing atomic; no syscall, polling thread, or GPU work here.
#pragma once
#include <atomic>
#include <cstdint>
#include <cerrno>
namespace NabuMetalCapture {
using Query = uint32_t (*)(void *);
class Gate {
    std::atomic<Query> query_{nullptr};
    void *device_ = nullptr;
public:
    // Called once while opening the frontend, before publishing its MTLDevice.
    void install(Query query, void *device) {
        device_ = device;
        query_.store(query, std::memory_order_release);
    }
    uint32_t generation() const {
        auto query = query_.load(std::memory_order_acquire);
        if (!query) return 0;
        const int saved = errno;
        uint32_t value = query(device_);
        errno = saved;
        return value;
    }
    bool matches(uint32_t generation) const {
        return generation && this->generation() == generation;
    }
};
static Gate gate;
}
static uint32_t nabuMetalCaptureGeneration() { return NabuMetalCapture::gate.generation(); }
static bool nabuMetalCaptureMatches(uint32_t generation) { return NabuMetalCapture::gate.matches(generation); }
