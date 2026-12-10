/* SPDX-License-Identifier: MIT */
#ifndef NABU_GPU_BACKING_CACHE_POLICY_H
#define NABU_GPU_BACKING_CACHE_POLICY_H
#include <stddef.h>
#include <stdint.h>

/* Kernel owned-BO backing cache limits and size-class eviction policy.
 * Inspired by K90 batch27: expand the reusable backing pool for Nabu's
 * 6 GiB RAM (still drained on low memorystatus_available_pages, allocation
 * retry, and client close) and protect large (>= 8 MiB) render-target /
 * texture backings from being evicted by small transient BO churn. */
enum : size_t {
    NabuGpuBackingCacheEntries = 192,
    NabuGpuBackingCacheBytes = 160u * 1024u * 1024u,
    NabuGpuBackingCacheObjectBytes = 32u * 1024u * 1024u,
    NabuGpuBackingCacheLargeBytes = 8u * 1024u * 1024u,
    NabuGpuBackingCacheLowPages = 32768
};

/* Select the eviction victim index in [0, count), or count if none is eligible.
 * - Small incoming BO (< 8 MiB): only evicts the oldest evictable small entry;
 *   never evicts a >= 8 MiB entry (caller rejects caching the small BO).
 * - Large incoming BO (>= 8 MiB): prefers the oldest evictable small entry
 *   first; falls back to the oldest evictable large entry only when no small
 *   entry remains. */
template <typename Entry, typename IsEvictable, typename GetBytes, typename GetSequence>
inline size_t NabuGpuSelectBackingEvict(const Entry *entries, size_t count,
    size_t incoming_bytes, IsEvictable is_evictable, GetBytes get_bytes,
    GetSequence get_sequence)
{
    size_t oldest_small = count;
    uint64_t oldest_small_seq = 0;
    size_t oldest_large = count;
    uint64_t oldest_large_seq = 0;
    const bool incoming_large = incoming_bytes >= NabuGpuBackingCacheLargeBytes;

    for (size_t i = 0; i < count; ++i) {
        if (!is_evictable(entries[i])) {
            continue;
        }
        const size_t entry_bytes = get_bytes(entries[i]);
        const uint64_t seq = get_sequence(entries[i]);
        if (entry_bytes < NabuGpuBackingCacheLargeBytes) {
            if (oldest_small == count || seq < oldest_small_seq) {
                oldest_small = i;
                oldest_small_seq = seq;
            }
        } else if (incoming_large) {
            if (oldest_large == count || seq < oldest_large_seq) {
                oldest_large = i;
                oldest_large_seq = seq;
            }
        }
    }

    if (oldest_small != count) {
        return oldest_small;
    }
    return incoming_large ? oldest_large : count;
}

/* Select the most recently freed (highest sequence) matching entry in [0, count),
 * or count if no entry matches. MRU reuse keeps warm pages in CPU/GPU caches
 * while letting cold entries age out at the eviction tail. */
template <typename Entry, typename IsMatch, typename GetSequence>
inline size_t NabuGpuSelectBackingReuse(const Entry *entries, size_t count,
    IsMatch is_match, GetSequence get_sequence)
{
    size_t best = count;
    uint64_t best_seq = 0;
    for (size_t i = 0; i < count; ++i) {
        if (!is_match(entries[i])) {
            continue;
        }
        const uint64_t seq = get_sequence(entries[i]);
        if (best == count || seq > best_seq) {
            best = i;
            best_seq = seq;
        }
    }
    return best;
}

#endif
