// SPDX-License-Identifier: MIT
// hackios002: export existing per-pass stamps during an explicit native window.
// No added GPU packet, per-draw WFI, or new renderer policy. Included by c_api.cpp.
#include <CoreFoundation/CoreFoundation.h>
#include <IOKit/IOKitLib.h>
#include <mach/mach_time.h>
#include <unistd.h>
#include <cstdlib>
#include <cerrno>
#include <mutex>

namespace {
constexpr uint64_t kHackiosProfile = 0x484b0000;
struct HackiosWindow {uint64_t start=0,deadline=0;uint32_t generation=0;};
std::mutex hackiosProfileLock;
HackiosWindow hackiosProfileWindow;
uint64_t hackiosNextPoll=0;
std::atomic<uint64_t> hackiosProfileSequence{0};
static bool webkit014Active();
static bool hackiosProfileEnabled() {
    static const bool enabled=[] {const char* p=getenv("HACKIOS_PASS_PROFILE");return p && !strcmp(p,"1");}();
    return enabled || webkit014Active();
}
static uint64_t hackiosNowNs() {
    static const mach_timebase_info_data_t tb=[] {mach_timebase_info_data_t v{};mach_timebase_info(&v);return v;}();
    uint64_t t=mach_absolute_time();return t/tb.denom*tb.numer+t%tb.denom*tb.numer/tb.denom;
}
static uint64_t hackiosNumber(CFDictionaryRef d,CFStringRef key) {
    CFTypeRef v=CFDictionaryGetValue(d,key);int64_t n=0;
    if(v && CFGetTypeID(v)==CFNumberGetTypeID())CFNumberGetValue((CFNumberRef)v,kCFNumberSInt64Type,&n);
    return n>0?uint64_t(n):0;
}
static HackiosWindow hackiosWindow(uint64_t now) {
    std::lock_guard<std::mutex> lock(hackiosProfileLock);
    if(now>=hackiosNextPoll) {
        hackiosNextPoll=now+100000000; // bounded control read; no worker or polling while device is idle
        HackiosWindow fresh;
        io_service_t s=IOServiceGetMatchingService(0,IOServiceMatching("NativeAdrenoGpuPublished"));
        if(s) {
            CFTypeRef v=IORegistryEntryCreateCFProperty(s,CFSTR("LastTraceResult"),nullptr,0);IOObjectRelease(s);
            if(v && CFGetTypeID(v)==CFDictionaryGetTypeID()) {
                auto d=(CFDictionaryRef)v;
                if(CFDictionaryGetValue(d,CFSTR("active"))==kCFBooleanTrue) {
                    fresh.start=hackiosNumber(d,CFSTR("start_us"))*1000;
                    fresh.deadline=hackiosNumber(d,CFSTR("deadline_us"))*1000;
                    fresh.generation=uint32_t(hackiosNumber(d,CFSTR("window")));
                }
            }
            if(v)CFRelease(v);
        }
        hackiosProfileWindow=fresh;l17publish(fresh.start,fresh.deadline,fresh.generation);
    }
    return now<hackiosProfileWindow.deadline?hackiosProfileWindow:HackiosWindow{};
}
static inline bool webkit014Name(const char *name) {
    return name && !strcmp(name, "com.apple.WebKit.GPU");
}
static bool webkit014Target() {
    static const bool target = webkit014Name(getprogname());
    return target;
}
static bool webkit014Active() {
    if (!webkit014Target()) return false;
    const int saved = errno;
    uint64_t now = hackiosNowNs();
    auto w = hackiosWindow(now);
    errno = saved;
    return w.generation && w.start <= now && now < w.deadline;
}
static void hackiosMarker(uint64_t identity,uint64_t stage,uint64_t a,uint64_t b) {
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
    (void)syscall(179,0x31ca81fcull,identity,stage,a,b);
#pragma clang diagnostic pop
}
#include "detail_control006.inc"
static void hackiosProfileCompleted(hakios::metal::CommandBuffer& cb,uint64_t committed,const hackios006::Decision& choice,bool mixed,uint64_t hits) {
    if(!hackiosProfileEnabled()){if(webkit014Target())hackios_detail::discard(&cb);return;}
    const int saved=errno;const uint64_t now=hackiosNowNs();const HackiosWindow window=hackiosWindow(now);
    if(!window.generation || committed<window.start || now>window.deadline) {hackios_detail::discard(&cb);errno=saved;return;}
    const uint64_t sequence=++hackiosProfileSequence;
    const auto passes=cb.passTimes();const auto& counts=cb.counts();
    hackiosMarker(sequence,kHackiosProfile,uint64_t(window.generation)<<32|uint32_t(cb.status()),passes.size());
    hackiosMarker(sequence,kHackiosProfile+1,uint64_t(counts.passes)<<32|counts.draws,uint64_t(counts.copies)<<32|counts.clears);
    hackiosMarker(sequence,kHackiosProfile+2,committed,now);
    hackiosMarker(sequence,kHackiosProfile+3,uint64_t(cb.skipped())<<32|counts.dispatches,uint64_t(counts.gmemPasses)<<32|counts.tiles);
    for(size_t i=0;i<passes.size();i++) {
        const auto& p=passes[i];uint64_t begin=0,end=0;bool present=cb.profilePassTicks(i,&begin,&end);
        hackiosMarker(sequence,kHackiosProfile+0x100+i*3,uint64_t(p.width)<<32|p.height,uint64_t(p.kind)<<32|p.draws);
        hackiosMarker(sequence,kHackiosProfile+0x101+i*3,begin,end);
        hackiosMarker(sequence,kHackiosProfile+0x102+i*3,uint64_t(p.tiles)<<32|uint64_t(p.attached)<<8|p.touched,present?1:0);
    }
    hackiosMarker(sequence,kHackiosProfile+4,passes.size(),now);
    if(hits)hackiosMarker(sequence,0x484f0000,window.generation,hits);
    if(ab006Enabled()) {
        constexpr uint64_t base=0x484e0000;
        const uint32_t flags=uint32_t(choice.gmem)|(uint32_t(choice.armed)<<1)|(uint32_t(mixed)<<2)|
            (uint32_t(!hackios006::settled(choice,committed,now,mixed))<<3);
        hackiosMarker(sequence,base,uint64_t(choice.generation)<<32|1u,uint64_t(choice.phase)<<32|flags);
        hackiosMarker(sequence,base+1,choice.created,committed);
        hackiosMarker(sequence,base+2,choice.phaseBegin,choice.phaseEnd);
        hackiosMarker(sequence,base+3,choice.start,choice.deadline);
    }
    hackiosDetailEmit(cb,sequence,window,committed,now);
    errno=saved;
}
}
