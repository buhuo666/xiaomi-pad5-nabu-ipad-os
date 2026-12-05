// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdint.h>

// Read only the configuration files needed to distinguish a bad registry from
// early SUID discovery. Payloads go to the caller's private runtime log.
namespace NabuRegistryDiagnostics {
using Logger = void (*)(const char *, ...);
struct Result {
    uint32_t files = 0, complete = 0, bytes = 0, limited = 0, short_files = 0;
    int first_error = 0;
};

template<class Store> Result capture(Store &store, Logger log) {
    static const char *const paths[] = {
        "/mnt/vendor/persist/sensors/registry/registry/lsm6dso_0_platform.config",
        "/mnt/vendor/persist/sensors/registry/registry/lsm6dso_0.accel.config",
        "/mnt/vendor/persist/sensors/registry/registry/lsm6dso_0.gyro.config",
        "/mnt/vendor/persist/sensors/registry/registry/ak0991x_0_platform.config",
        "/mnt/vendor/persist/sensors/registry/registry/ak0991x_0.mag.config",
        "/mnt/vendor/persist/sensors/registry/registry/sns_reg_config"
    };
    constexpr uint32_t Limit = 16u << 10, Chunk = 64;
    static const char digits[] = "0123456789abcdef";
    uint8_t buffer[Chunk]; char hex[2 * Chunk + 1];
    Result summary;
    for (const char *path : paths) {
        ++summary.files;
        void *handle = nullptr; uint32_t size = 0, offset = 0;
        int error = store.open(path, "rb", handle, size);
        log("NABU REGISTRY SNAPSHOT: path=%s open=%d size=%u limit=%u\n", path, error, size, Limit);
        if (error) {
            if (!summary.first_error) summary.first_error = error;
            continue;
        }
        if (size > Limit) ++summary.limited;
        else while (offset < size) {
            uint32_t wanted = size - offset;
            if (wanted > Chunk) wanted = Chunk;
            uint32_t actual = 0;
            error = store.read(handle, offset, buffer, wanted, actual);
            for (uint32_t i = 0; i < actual; ++i) {
                hex[2*i] = digits[buffer[i] >> 4]; hex[2*i+1] = digits[buffer[i] & 15];
            }
            hex[2*actual] = 0;
            log("NABU REGISTRY BYTES: path=%s offset=%u requested=%u bytes=%u status=%d hex=%s\n",
                path, offset, wanted, actual, error, hex);
            offset += actual; summary.bytes += actual;
            if (error || actual < wanted) break;
        }
        if (error && !summary.first_error) summary.first_error = error;
        int closed = store.close(handle);
        if (closed && !summary.first_error) summary.first_error = closed;
        bool complete = size <= Limit && offset == size && !error && !closed;
        if (complete) ++summary.complete;
        else if (size <= Limit && offset < size) ++summary.short_files;
        log("NABU REGISTRY SNAPSHOT: path=%s read=%u size=%u read-status=%d close=%d complete=%u limited=%u\n",
            path, offset, size, error, closed, unsigned(complete), unsigned(size > Limit));
    }
    log("NABU REGISTRY SNAPSHOT: files=%u complete=%u bytes=%u limited=%u short=%u first-error=%d\n",
        summary.files, summary.complete, summary.bytes, summary.limited, summary.short_files, summary.first_error);
    return summary;
}
}
