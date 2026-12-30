"""Run the generated driver's state machine with simulated clock and vnode I/O."""
from pathlib import Path
import subprocess
import sys
import tempfile

PREAMBLE = r"""
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <cerrno>
#include <openssl/sha.h>
#include <openssl/rand.h>
using IOReturn = int;
enum { kIOReturnSuccess, kIOReturnNotReadable, kIOReturnNotPermitted,
       kIOReturnUnsupported, kIOReturnNoMemory, kIOReturnIOError };
#define IONew(T,n) new T[n]
#define IODelete(p,T,n) delete[] p
#define NSEC_PER_SEC 1000000000ULL
void read_random(void *out, size_t n) { assert(RAND_bytes((unsigned char*)out, n)==1); }
"""
CLOCK = """
static uint64_t now = 100000;
static uint64_t uptimeNanoseconds() { return now * NSEC_PER_SEC; }
static uint64_t calendarSeconds() { return now; }
"""
IO = """
enum uio_rw { UIO_READ, UIO_WRITE };
static HKRecord disk[2];
static bool present[2], failWrite, failRead;
static int fileIO(uio_rw rw, int slot, HKRecord *record) {
    if (rw == UIO_WRITE) {
        if (failWrite) return EIO;
        disk[slot] = *record;
        present[slot] = true;
    } else {
        if (failRead) return EIO;
        if (!present[slot]) return ENOENT;
        *record = disk[slot];
    }
    return 0;
}
"""
LOCK = r"""
static void proc_selfname(char*, int) {}
static int proc_selfpid() { return 1; }
static IOReturn request(unsigned selector) {
    IOReturn ret = kIOReturnUnsupported;
    bool changed = false;
    switch (selector) {
    SELECTORS
    }
    return ret;
}
"""
TEST = r"""
static void boot() { gKS = {}; load(); }
int main() {
    bool changed = false, first = false;
    auto set = [&](const char *old, const char *value) {
        return changeSecret((const uint8_t*)old, strlen(old), (const uint8_t*)value,
            strlen(value), (const uint8_t*)"kind", 4, &changed, &first);
    };
    auto check = [&](const char *s) {
        return tryPasscode((const uint8_t*)s, strlen(s), true, &changed, &first);
    };
    boot();
    assert(gKS.loaded && lockState()==3);
    failWrite = true;
    assert(set("", "123456")==kIOReturnIOError && lockState()==3);
    failWrite = false;
    assert(set("", "123456")==0 && lockState()==0);
    assert(request(kAKSAssertHold)==0);
    assert(request(kAKSLockDevice)==0 && lockState()==1);
    assert(request(kAKSAssertHold)==kAKSBlocked);
    assert(check("123456")==0 && lockState()==0);
    assert(request(kAKSLockDeviceNow)==0 && lockState()==1);
    first = false;
    boot();
    assert(gKS.loaded && lockState()==1 && !gKS.unlockedOnce);
    assert(gKS.record.blobLength==4 && !memcmp(gKS.record.blob,"kind",4));
    assert(check("000000")==kAKSWrongPasscode && lockState()==1);
    assert(check("123456")==0 && lockState()==0 && first);
    assert(set("wrong","")==kAKSWrongPasscode);
    assert(set("123456","654321")==0);
    boot();
    assert(check("123456")==kAKSWrongPasscode && lockState()==1);
    for(int i=1;i<5;i++) assert(check("bad")==kAKSWrongPasscode);
    boot();
    assert(check("654321")==kAKSBlocked && lockState()==1);
    now += secondsBlocked()+1;
    assert(check("654321")==0 && lockState()==0);
    failRead = true;
    boot();
    assert(!gKS.loaded && gKS.locked);
    failRead = false;
    boot();
    assert(gKS.loaded && lockState()==1);
    assert(set("654321","")==0);
    boot();
    assert(gKS.loaded && lockState()==3);
    disk[0].magic = disk[1].magic = 0;
    boot();
    assert(!gKS.loaded && gKS.locked);
    puts("PASS: driver state machine (simulated I/O)");
}
"""


def main():
    source = Path(sys.argv[1]).read_text()

    def section(start, end):
        pos = source.index(start)
        return source[pos:source.index(end, pos)]

    program = "".join([
        PREAMBLE, section("enum {", "static IOLock"),
        section("static struct {", "static uint64_t\nuptimeNanoseconds"), CLOCK,
        section("/* The delay after", "static int\nfileIO"), IO,
        section("static int\npersist", "static void\nannounce"),
        LOCK.replace("SELECTORS", section("case kAKSAssertHold:", "case kAKSUnlockDevice:")), TEST,
    ])
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "state"
        subprocess.run(["g++", "-std=c++17", "-O2", "-Wno-deprecated-declarations",
                        "-Wno-format", "-x", "c++", "-", "-o", exe, "-lcrypto"],
                       input=program, text=True, check=True)
        subprocess.run([exe], check=True)


if __name__ == "__main__":
    main()
