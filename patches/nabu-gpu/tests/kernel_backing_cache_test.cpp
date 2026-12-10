// Host test for XIAOMI_PAD5-NABU/patches/nabu-gpu/NabuGpuBackingCachePolicy.h
// Covers K90 batch27 large-BO eviction protection, MRU reuse selection,
// quarantine exclusion, and expanded 160 MiB / 192-entry / 32 MiB object bounds.
#include "../NabuGpuBackingCachePolicy.h"

#include <cassert>
#include <cstdint>
#include <cstdio>

namespace {

struct FakeEntry {
    bool present = false;
    bool quarantined = false;
    size_t bytes = 0;
    uint64_t sequence = 0;
    uint32_t tag = 0;
};

struct FakeCache {
    FakeEntry slots[NabuGpuBackingCacheEntries]{};
    size_t count = 0;
    size_t totalBytes = 0;
    uint64_t seq = 0;
    uint64_t evictions = 0;
    uint64_t smallEvictions = 0;
    uint64_t largeEvictions = 0;
    uint64_t rejects = 0;

    bool insert(size_t bytes, uint32_t tag, bool quarantined = false) {
        if (!bytes || bytes > NabuGpuBackingCacheObjectBytes) {
            ++rejects;
            return false;
        }
        while (count == NabuGpuBackingCacheEntries ||
               totalBytes > NabuGpuBackingCacheBytes - bytes) {
            const size_t victim = NabuGpuSelectBackingEvict(
                slots, NabuGpuBackingCacheEntries, bytes,
                [](const FakeEntry& e) { return e.present && !e.quarantined; },
                [](const FakeEntry& e) { return e.bytes; },
                [](const FakeEntry& e) { return e.sequence; });
            if (victim == NabuGpuBackingCacheEntries) {
                ++rejects;
                return false;
            }
            if (slots[victim].bytes >= NabuGpuBackingCacheLargeBytes) {
                ++largeEvictions;
            } else {
                ++smallEvictions;
            }
            totalBytes -= slots[victim].bytes;
            --count;
            slots[victim] = {};
            ++evictions;
        }
        for (auto& e : slots) {
            if (!e.present) {
                e = {true, quarantined, bytes, ++seq, tag};
                totalBytes += bytes;
                ++count;
                return true;
            }
        }
        ++rejects;
        return false;
    }

    bool take(size_t bytes, uint32_t* outTag) {
        const size_t hit = NabuGpuSelectBackingReuse(
            slots, NabuGpuBackingCacheEntries,
            [bytes](const FakeEntry& e) {
                return e.present && !e.quarantined && e.bytes == bytes;
            },
            [](const FakeEntry& e) { return e.sequence; });
        if (hit == NabuGpuBackingCacheEntries) {
            return false;
        }
        if (outTag) *outTag = slots[hit].tag;
        totalBytes -= slots[hit].bytes;
        --count;
        slots[hit] = {};
        return true;
    }
};

void testSmallBurstProtectsLargeRenderTargets() {
    FakeCache c;
    constexpr size_t kLarge = 16u * 1024u * 1024u;
    constexpr size_t kSmall = 64u * 1024u;

    // Seed 4x 16 MiB large render targets (64 MiB total).
    for (uint32_t i = 1; i <= 4; ++i) {
        assert(c.insert(kLarge, 100 + i));
    }
    assert(c.count == 4);
    assert(c.totalBytes == 4 * kLarge);

    // Burst 260 small 64 KiB transient BOs (exceeds 192 entry cap).
    for (uint32_t i = 1; i <= 260; ++i) {
        assert(c.insert(kSmall, 1000 + i));
    }
    // Every eviction must have come from small entries; ZERO large evictions.
    assert(c.largeEvictions == 0);
    assert(c.smallEvictions > 0);
    assert(c.count == NabuGpuBackingCacheEntries);

    // All 4 large BOs must still hit, in MRU order (104, 103, 102, 101).
    for (uint32_t expected = 104; expected >= 101; --expected) {
        uint32_t tag = 0;
        assert(c.take(kLarge, &tag));
        assert(tag == expected);
    }
    assert(!c.take(kLarge, nullptr));
}

void testFullLargeCacheRejectsSmallInsteadOfEvictingLarge() {
    FakeCache c;
    constexpr size_t kHuge = 32u * 1024u * 1024u;

    // Fill all 160 MiB with 5x 32 MiB large BOs (also verifies 32 MiB object cap).
    for (uint32_t i = 1; i <= 5; ++i) {
        assert(c.insert(kHuge, 200 + i));
    }
    assert(c.totalBytes == NabuGpuBackingCacheBytes);
    assert(c.count == 5);

    // A 4 KiB small BO must be rejected rather than evicting a 32 MiB BO.
    assert(!c.insert(4096, 999));
    assert(c.largeEvictions == 0);
    assert(c.rejects == 1);
    assert(c.count == 5);
    assert(c.totalBytes == NabuGpuBackingCacheBytes);

    // Oversized (> 32 MiB) is rejected.
    assert(!c.insert(NabuGpuBackingCacheObjectBytes + 4096, 998));
    assert(c.rejects == 2);

    // A new 32 MiB large BO IS allowed to evict the oldest 32 MiB BO (FIFO).
    assert(c.insert(kHuge, 206));
    assert(c.largeEvictions == 1);
    assert(c.count == 5);
    assert(c.totalBytes == NabuGpuBackingCacheBytes);

    // MRU order should be 206, 205, 204, 203, 202 (201 was evicted).
    for (uint32_t expected = 206; expected >= 202; --expected) {
        uint32_t tag = 0;
        assert(c.take(kHuge, &tag));
        assert(tag == expected);
    }
    assert(c.count == 0);
    assert(c.totalBytes == 0);
}

void testLargeIncomingPrefersEvictingSmallBeforeLarge() {
    FakeCache c;
    constexpr size_t kLarge = 32u * 1024u * 1024u;
    constexpr size_t kSmall = 4u * 1024u * 1024u;

    // 4x 32 MiB (128 MiB) + 8x 4 MiB (32 MiB) = 160 MiB full.
    for (uint32_t i = 1; i <= 4; ++i) assert(c.insert(kLarge, 300 + i));
    for (uint32_t i = 1; i <= 8; ++i) assert(c.insert(kSmall, 400 + i));
    assert(c.totalBytes == NabuGpuBackingCacheBytes);

    // Inserting one 32 MiB large BO must evict the 8x 4 MiB small BOs, NOT the older 32 MiB BOs.
    assert(c.insert(kLarge, 305));
    assert(c.smallEvictions == 8);
    assert(c.largeEvictions == 0);
    assert(c.count == 5);
    assert(c.totalBytes == NabuGpuBackingCacheBytes);
}

void testQuarantinedEntriesSkippedForReuseAndEvict() {
    FakeCache c;
    constexpr size_t kLarge = 32u * 1024u * 1024u;

    // 5x 32 MiB quarantined entries fill 160 MiB.
    for (uint32_t i = 1; i <= 5; ++i) {
        assert(c.insert(kLarge, 500 + i, /*quarantined=*/true));
    }
    // Reuse must skip all quarantined entries.
    assert(!c.take(kLarge, nullptr));
    // Even a large incoming BO cannot evict quarantined entries.
    assert(!c.insert(kLarge, 506, false));
    assert(c.evictions == 0);
    assert(c.rejects == 1);
}

}  // namespace

int main() {
    static_assert(NabuGpuBackingCacheEntries == 192, "expected 192 entries");
    static_assert(NabuGpuBackingCacheBytes == 160u * 1024u * 1024u, "expected 160 MiB budget");
    static_assert(NabuGpuBackingCacheObjectBytes == 32u * 1024u * 1024u, "expected 32 MiB object cap");
    static_assert(NabuGpuBackingCacheLargeBytes == 8u * 1024u * 1024u, "expected 8 MiB large class");

    testSmallBurstProtectsLargeRenderTargets();
    testFullLargeCacheRejectsSmallInsteadOfEvictingLarge();
    testLargeIncomingPrefersEvictingSmallBeforeLarge();
    testQuarantinedEntriesSkippedForReuseAndEvict();
    std::puts("KERNEL_BACKING_CACHE_TEST_PASS");
    return 0;
}
