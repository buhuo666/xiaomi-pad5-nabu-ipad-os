// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "NabuSensorRegistry.h"
#ifdef NABU_SENSOR_REGISTRY_HOST
#include "NabuSensorRegistryHost.h"
#else
#include <IOKit/IOLib.h>
#include <sys/errno.h>
#include <sys/fcntl.h>
#include <sys/mount.h>
#include <sys/uio.h>
#include <sys/vnode.h>
#include <sys/vnode_if.h>
#include <sys/dirent.h>
#include <libkern/libkern.h>
// Exported by the matched 8796 kernel; hidden behind XNU_KERNEL_PRIVATE in
// the public header although its arguments are all public KPI types.
extern "C" int VNOP_READDIR(vnode_t, uio_t, int, int *, int *, vfs_context_t);
extern "C" int VNOP_MKDIR(vnode_t, vnode_t *, componentname *, vnode_attr *, vfs_context_t);
extern "C" int VNOP_RENAME(vnode_t, vnode_t, componentname *, vnode_t, vnode_t, componentname *, vfs_context_t);
extern "C" int VNOP_REMOVE(vnode_t, vnode_t, componentname *, int, vfs_context_t);
extern "C" vfs_context_t vfs_context_kernel(void);
#endif
#include "NabuFastRpcArchive.h"

namespace {
constexpr unsigned PathBytes = 384;
struct Handle { vnode_t vnode; int flags; };

int vnode_size(vnode_t vnode, uint32_t &size) {
    vnode_attr attr;
    VATTR_INIT(&attr); VATTR_WANTED(&attr, va_data_size);
    int error = vnode_getattr(vnode, &attr, vfs_context_kernel());
    if (!error && !VATTR_IS_SUPPORTED(&attr, va_data_size)) error = ENOTSUP;
    if (!error && attr.va_data_size > UINT32_MAX) error = EFBIG;
    if (!error) size = uint32_t(attr.va_data_size);
    return error;
}

int sync_node(vnode_t vnode) {
    return VNOP_FSYNC(vnode, MNT_WAIT, vfs_context_kernel());
}

// VNOPs accept a component name as in the kernel's NFS server. These names
// are canonical single components of the private registry namespace.
componentname component(char *name, unsigned operation) {
    componentname c{};
    c.cn_nameiop = operation;
    c.cn_flags = ISLASTCN | MAKEENTRY;
#ifdef BSD_KERNEL_PRIVATE
    c.cn_context = vfs_context_kernel();
#else
    c.cn_reserved1 = vfs_context_kernel();
#endif
    c.cn_nameptr = name; c.cn_namelen = int(strlen(name));
    return c;
}

int parent(const char *path, char *buffer, char *&name, vnode_t &directory) {
    size_t bytes = strlen(path);
    if (bytes >= PathBytes) return ENAMETOOLONG;
    memcpy(buffer, path, bytes + 1);
    char *slash = nullptr;
    for (char *at = buffer; *at; ++at) if (*at == '/') slash = at;
    if (!slash || slash == buffer || !slash[1]) return EINVAL;
    *slash = 0; name = slash + 1;
    int error = vnode_lookup(buffer, 0, &directory, vfs_context_kernel());
    if (!error && vnode_vtype(directory) != VDIR) {
        vnode_put(directory); directory = nullptr; return ENOTDIR;
    }
    return error;
}

int make_directory(const char *path, uint32_t mode) {
    vnode_t existing = nullptr;
    int error = vnode_lookup(path, VNODE_LOOKUP_NOFOLLOW, &existing, vfs_context_kernel());
    if (!error) { vnode_put(existing); return EEXIST; }
    if (error != ENOENT) return error;
    char buffer[PathBytes], *name; vnode_t directory = nullptr, created = nullptr;
    error = parent(path, buffer, name, directory);
    if (error) return error;
    auto c = component(name, CREATE);
    vnode_attr attr;
    VATTR_INIT(&attr); VATTR_SET(&attr, va_type, VDIR);
    VATTR_SET(&attr, va_mode, mode & 0777u);
    VATTR_SET(&attr, va_uid, 0); VATTR_SET(&attr, va_gid, 0);
    error = VNOP_MKDIR(directory, &created, &c, &attr, vfs_context_kernel());
    if (!error) {
        vnode_update_identity(created, directory, name, c.cn_namelen, c.cn_hash,
            VNODE_UPDATE_NAME | VNODE_UPDATE_PARENT);
        cache_purge_negatives(directory);
        error = sync_node(directory);
    }
    if (created) vnode_put(created);
    vnode_put(directory);
    return error;
}

int ensure_directory(const char *path) {
    vnode_t existing = nullptr;
    int error = vnode_lookup(path, VNODE_LOOKUP_NOFOLLOW, &existing, vfs_context_kernel());
    if (!error) {
        bool directory = vnode_vtype(existing) == VDIR;
        vnode_put(existing); return directory ? 0 : ENOTDIR;
    }
    if (error != ENOENT) return error;
    return make_directory(path, 0700);
}

int ensure_parents(char *path) {
    size_t root = strlen(NabuSensorRegistry::LocalRoot);
    for (char *at = path + root; *at; ++at) if (*at == '/') {
        *at = 0; int error = ensure_directory(path); *at = '/';
        if (error) return error;
    }
    return 0;
}

int open_native(const char *path, int flags, void *&output, uint32_t &size) {
    output = nullptr;
    auto h = static_cast<Handle *>(IOMalloc(sizeof(Handle)));
    if (!h) return ENOMEM;
    h->vnode = nullptr; h->flags = flags;
    int error = vnode_open(path, flags, 0600, VNODE_LOOKUP_NOFOLLOW, &h->vnode, vfs_context_kernel());
    if (!error && vnode_vtype(h->vnode) != VREG) error = EISDIR;
    if (!error) error = vnode_size(h->vnode, size);
    if (error) {
        if (h->vnode) vnode_close(h->vnode, flags, vfs_context_kernel());
        IOFree(h, sizeof(Handle)); return error;
    }
    output = h; return 0;
}

int rename_native(const char *source, const char *destination) {
    char from[PathBytes], to[PathBytes], *from_name, *to_name;
    vnode_t fd = nullptr, td = nullptr, file = nullptr, replaced = nullptr;
    int error = parent(source, from, from_name, fd);
    if (!error) error = parent(destination, to, to_name, td);
    if (!error) error = vnode_lookup(source, VNODE_LOOKUP_NOFOLLOW, &file, vfs_context_kernel());
    if (!error && vnode_vtype(file) != VREG) error = EISDIR;
    if (!error) {
        error = vnode_lookup(destination, VNODE_LOOKUP_NOFOLLOW, &replaced, vfs_context_kernel());
        if (error == ENOENT) error = 0;
    }
    if (!error) {
        auto fc = component(from_name, DELETE), tc = component(to_name, RENAME);
        error = VNOP_RENAME(fd, file, &fc, td, replaced, &tc, vfs_context_kernel());
        if (!error) {
            vnode_update_identity(file, td, to_name, tc.cn_namelen, tc.cn_hash,
                VNODE_UPDATE_NAME | VNODE_UPDATE_PARENT | VNODE_UPDATE_CACHE);
            cache_purge_negatives(td);
            error = sync_node(td);
            if (!error && fd != td) error = sync_node(fd);
        }
    }
    if (replaced) vnode_put(replaced);
    if (file) vnode_put(file);
    if (td) vnode_put(td);
    if (fd) vnode_put(fd);
    return error;
}

int remove_native(const char *path) {
    char buffer[PathBytes], *name; vnode_t directory = nullptr, file = nullptr;
    int error = parent(path, buffer, name, directory);
    if (!error) error = vnode_lookup(path, VNODE_LOOKUP_NOFOLLOW, &file, vfs_context_kernel());
    if (!error && vnode_vtype(file) != VREG) error = EISDIR;
    if (!error) {
        auto c = component(name, DELETE);
        error = VNOP_REMOVE(directory, file, &c, 0, vfs_context_kernel());
        if (!error) { cache_purge(file); error = sync_node(directory); }
    }
    if (file) vnode_put(file);
    if (directory) vnode_put(directory);
    return error;
}
}

bool NabuSensorRegistry::owns(const char *path) {
    size_t bytes = strlen(RemoteRoot);
    return !strncmp(path, RemoteRoot, bytes) && (path[bytes] == '/' || path[bytes] == 0);
}

int NabuSensorRegistry::local_path(const char *path, char *output, unsigned capacity) {
    if (!owns(path)) return EACCES;
    size_t base = strlen(LocalRoot);
    if (base + 1 > capacity) return ENAMETOOLONG;
    memcpy(output, LocalRoot, base + 1);
    unsigned used = unsigned(base);
    const char *at = path + strlen(RemoteRoot);
    while (*at) {
        while (*at == '/') ++at;
        if (!*at) break;
        const char *end = at; while (*end && *end != '/') ++end;
        size_t n = size_t(end - at);
        if (n == 1 && at[0] == '.') {}
        else if (n == 2 && at[0] == '.' && at[1] == '.') {
            if (used == base) return EACCES;
            while (used > base && output[used - 1] != '/') --used;
            output[--used] = 0;
        } else {
            if (used + n + 2 > capacity) return ENAMETOOLONG;
            output[used++] = '/'; memcpy(output + used, at, n);
            used += unsigned(n); output[used] = 0;
        }
        at = end;
    }
    return 0;
}

int NabuSensorRegistry::initialize(const NabuFastRpc::Archive &archive) {
    seeded_files = seeded_directories = 0;
    int error = ensure_directory(LocalRoot);
    if (error) return error;
    for (unsigned index = 0; index < archive.entries(); ++index) {
        const char *remote; const uint8_t *data; uint32_t bytes; bool is_directory;
        if (!archive.get(index, remote, data, bytes, is_directory)) return EINVAL;
        if (!owns(remote)) continue;
        char path[PathBytes]; error = local_path(remote, path, sizeof path);
        if (!error) error = ensure_parents(path);
        if (error) return error;
        vnode_t existing = nullptr;
        error = vnode_lookup(path, VNODE_LOOKUP_NOFOLLOW, &existing, vfs_context_kernel());
        if (!error) {
            bool compatible = vnode_vtype(existing) == (is_directory ? VDIR : VREG);
            vnode_put(existing);
            if (!compatible) return EINVAL;
            continue; // Never replace persisted calibration or runtime updates.
        }
        if (error != ENOENT) return error;
        if (is_directory) {
            error = make_directory(path, 0700);
            if (!error) ++seeded_directories;
        } else {
            // Publish only a fully written, flushed seed; interrupted seeds are
            // retried via the separate temporary name on the next initialization.
            char temporary[PathBytes]; size_t n = strlen(path);
            if (n + 6 >= sizeof temporary) return ENAMETOOLONG;
            memcpy(temporary, path, n); memcpy(temporary + n, ".seed", 6);
            void *handle = nullptr; uint32_t size = 0, actual = 0;
            error = open_native(temporary, FWRITE | O_CREAT | O_TRUNC, handle, size);
            if (!error) error = write(handle, 0, data, bytes, actual);
            if (!error && actual != bytes) error = EIO;
            if (handle) { int closed = close(handle); if (!error) error = closed; }
            if (!error) error = rename_native(temporary, path);
            if (!error) ++seeded_files;
        }
        if (error) return error;
    }
    return 0;
}

int NabuSensorRegistry::open(const char *path, const char *mode, void *&handle, uint32_t &size) {
    handle = nullptr;
    if (!mode[0]) return EINVAL;
    char first = mode[0]; bool plus = false, binary = false;
    for (const char *at = mode + 1; *at; ++at) {
        if (*at == '+' && !plus) plus = true;
        else if (*at == 'b' && !binary) binary = true;
        else return EINVAL;
    }
    int flags;
    if (first == 'r') flags = FREAD | (plus ? FWRITE : 0);
    else if (first == 'w') flags = FWRITE | O_CREAT | O_TRUNC | (plus ? FREAD : 0);
    else if (first == 'a') flags = FWRITE | O_CREAT | O_APPEND | (plus ? FREAD : 0);
    else return EINVAL;
    char actual[PathBytes]; int error = local_path(path, actual, sizeof actual);
    return error ? error : open_native(actual, flags, handle, size);
}

int NabuSensorRegistry::read(void *opaque, uint32_t offset, uint8_t *output, uint32_t wanted, uint32_t &actual) {
    auto h = static_cast<Handle *>(opaque); actual = 0;
    if (!h || !(h->flags & FREAD)) return EBADF;
    if (wanted > INT32_MAX) return EINVAL;
    int residual = int(wanted); auto ctx = vfs_context_kernel();
    int error = vn_rdwr(UIO_READ, h->vnode, reinterpret_cast<caddr_t>(output), int(wanted), offset,
        UIO_SYSSPACE, 0, vfs_context_ucred(ctx), &residual, vfs_context_proc(ctx));
    if (residual >= 0 && unsigned(residual) <= wanted) actual = wanted - unsigned(residual);
    return error;
}

int NabuSensorRegistry::write(void *opaque, uint32_t offset, const uint8_t *input, uint32_t bytes, uint32_t &actual) {
    auto h = static_cast<Handle *>(opaque); actual = 0;
    if (!h || !(h->flags & FWRITE)) return EBADF;
    if (bytes > INT32_MAX || uint64_t(offset) + bytes > UINT32_MAX) return EFBIG;
    int residual = int(bytes); auto ctx = vfs_context_kernel();
    int error = vn_rdwr(UIO_WRITE, h->vnode, reinterpret_cast<caddr_t>(const_cast<uint8_t *>(input)),
        int(bytes), offset, UIO_SYSSPACE, IO_UNIT | ((h->flags & O_APPEND) ? IO_APPEND : 0),
        vfs_context_ucred(ctx), &residual, vfs_context_proc(ctx));
    if (residual >= 0 && unsigned(residual) <= bytes) actual = bytes - unsigned(residual);
    return error;
}

int NabuSensorRegistry::size(void *opaque, uint32_t &size) {
    auto h = static_cast<Handle *>(opaque);
    return h ? vnode_size(h->vnode, size) : EBADF;
}
int NabuSensorRegistry::flush(void *opaque) {
    auto h = static_cast<Handle *>(opaque);
    return h ? sync_node(h->vnode) : EBADF;
}
int NabuSensorRegistry::close(void *opaque) {
    auto h = static_cast<Handle *>(opaque);
    if (!h) return EBADF;
    int error = (h->flags & FWRITE) ? sync_node(h->vnode) : 0;
    int closed = vnode_close(h->vnode, h->flags, vfs_context_kernel());
    IOFree(h, sizeof(Handle)); return error ? error : closed;
}
int NabuSensorRegistry::truncate(void *opaque, uint32_t size) {
    auto h = static_cast<Handle *>(opaque);
    if (!h || !(h->flags & FWRITE)) return EBADF;
    vnode_attr attr; VATTR_INIT(&attr); VATTR_SET(&attr, va_data_size, size);
    return vnode_setattr(h->vnode, &attr, vfs_context_kernel());
}

int NabuSensorRegistry::stat(const char *path, bool &directory, uint32_t &size) {
    int64_t seconds, nanoseconds;
    return stat(path, directory, size, seconds, nanoseconds);
}
int NabuSensorRegistry::stat(const char *path, bool &directory, uint32_t &size,
                             int64_t &seconds, int64_t &nanoseconds) {
    char actual[PathBytes]; int error = local_path(path, actual, sizeof actual);
    vnode_t vnode = nullptr;
    if (!error) error = vnode_lookup(actual, VNODE_LOOKUP_NOFOLLOW, &vnode, vfs_context_kernel());
    if (!error) {
        directory = vnode_vtype(vnode) == VDIR;
        if (!directory && vnode_vtype(vnode) != VREG) error = EINVAL;
        else {
            vnode_attr attr; VATTR_INIT(&attr);
            VATTR_WANTED(&attr, va_data_size); VATTR_WANTED(&attr, va_modify_time);
            error = vnode_getattr(vnode, &attr, vfs_context_kernel());
            if (!error && (!VATTR_IS_SUPPORTED(&attr, va_modify_time) ||
                (!directory && !VATTR_IS_SUPPORTED(&attr, va_data_size)))) error = ENOTSUP;
            if (!error && !directory && attr.va_data_size > UINT32_MAX) error = EFBIG;
            if (!error) {
                size = directory ? 0 : uint32_t(attr.va_data_size);
                seconds = attr.va_modify_time.tv_sec; nanoseconds = attr.va_modify_time.tv_nsec;
            }
        }
    }
    if (vnode) vnode_put(vnode);
    return error;
}

int NabuSensorRegistry::list(const char *path, unsigned index, char *name, unsigned capacity, uint32_t &size) {
    char actual[PathBytes]; int error = local_path(path, actual, sizeof actual);
    if (error) return -error;
    vnode_t directory = nullptr;
    error = vnode_lookup(actual, VNODE_LOOKUP_NOFOLLOW, &directory, vfs_context_kernel());
    if (error) return -error;
    if (vnode_vtype(directory) != VDIR) { vnode_put(directory); return -ENOTDIR; }
    constexpr unsigned BufferBytes = 4096;
    auto buffer = static_cast<uint8_t *>(IOMalloc(BufferBytes));
    if (!buffer) { vnode_put(directory); return -ENOMEM; }
    unsigned found = 0; off_t offset = 0; int eof = 0, answer = 0;
    while (!eof && !error && !answer) {
        uio_t uio = uio_create(1, offset, UIO_SYSSPACE, UIO_READ);
        if (!uio) { error = ENOMEM; break; }
        error = uio_addiov(uio, reinterpret_cast<user_addr_t>(buffer), BufferBytes);
        int entries = 0;
        if (!error) error = VNOP_READDIR(directory, uio, VNODE_READDIR_EXTENDED, &eof, &entries, vfs_context_kernel());
        unsigned bytes = BufferBytes - unsigned(uio_resid(uio)); off_t next = uio_offset(uio);
        uio_free(uio);
        if (error) break;
        for (unsigned at = 0; at < bytes;) {
            constexpr unsigned HeaderBytes = __builtin_offsetof(direntry, d_name);
            if (bytes - at < HeaderBytes) { error = EIO; break; }
            uint64_t ino; uint16_t reclen, namlen;
            memcpy(&ino, buffer + at + __builtin_offsetof(direntry, d_ino), sizeof ino);
            memcpy(&reclen, buffer + at + __builtin_offsetof(direntry, d_reclen), sizeof reclen);
            memcpy(&namlen, buffer + at + __builtin_offsetof(direntry, d_namlen), sizeof namlen);
            const char *entry_name = reinterpret_cast<const char *>(buffer + at + HeaderBytes);
            if (reclen < HeaderBytes + 1 || reclen > bytes - at || HeaderBytes + namlen + 1 > reclen) {
                error = EIO; break;
            }
            at += reclen;
            if (!ino || !namlen ||
                (namlen == 1 && entry_name[0] == '.') ||
                (namlen == 2 && entry_name[0] == '.' && entry_name[1] == '.')) continue;
            if (found++ != index) continue;
            if (namlen >= capacity) { error = ENAMETOOLONG; break; }
            memcpy(name, entry_name, namlen); name[namlen] = 0;
            char child[PathBytes]; size_t n = strlen(path);
            if (n + namlen + 2 > sizeof child) { error = ENAMETOOLONG; break; }
            memcpy(child, path, n); child[n++] = '/'; memcpy(child + n, name, namlen + 1);
            bool is_directory; error = stat(child, is_directory, size);
            if (!error) answer = 1;
            break;
        }
        if (!answer && !eof && next == offset) error = EIO;
        offset = next;
    }
    IOFree(buffer, BufferBytes); vnode_put(directory);
    return error ? -error : answer;
}

int NabuSensorRegistry::mkdir(const char *path, uint32_t mode) {
    char actual[PathBytes]; int error = local_path(path, actual, sizeof actual);
    return error ? error : make_directory(actual, mode);
}
int NabuSensorRegistry::rename(const char *from, const char *to) {
    char source[PathBytes], destination[PathBytes];
    int error = local_path(from, source, sizeof source);
    if (!error) error = local_path(to, destination, sizeof destination);
    return error ? error : rename_native(source, destination);
}
int NabuSensorRegistry::remove(const char *path) {
    char actual[PathBytes]; int error = local_path(path, actual, sizeof actual);
    return error ? error : remove_native(actual);
}
