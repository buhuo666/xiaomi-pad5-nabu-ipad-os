// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdint.h>
namespace NabuFastRpc { class Archive; }

// The DSP's Android registry namespace is projected into iPadOS Data APFS.
// Handles own native vnode references; callers must close every successful open.
class NabuSensorRegistry {
public:
    static constexpr const char *RemoteRoot = "/mnt/vendor/persist/sensors";
    static constexpr const char *LocalRoot = "/private/var/db/nabu-sensors";
    static bool owns(const char *path);
    static int local_path(const char *path, char *output, unsigned capacity);
    int initialize(const NabuFastRpc::Archive &);
    int open(const char *, const char *, void *&, uint32_t &);
    int read(void *, uint32_t, uint8_t *, uint32_t, uint32_t &);
    int write(void *, uint32_t, const uint8_t *, uint32_t, uint32_t &);
    int size(void *, uint32_t &);
    int flush(void *);
    int close(void *);
    int truncate(void *, uint32_t);
    int stat(const char *, bool &, uint32_t &);
    int stat(const char *, bool &, uint32_t &, int64_t &, int64_t &);
    int list(const char *, unsigned, char *, unsigned, uint32_t &); // 1 entry, 0 EOF, -errno
    int mkdir(const char *, uint32_t);
    int rename(const char *, const char *);
    int remove(const char *);
    unsigned seeded_files = 0, seeded_directories = 0;
};
