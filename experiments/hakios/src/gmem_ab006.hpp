// SPDX-License-Identifier: MIT
// Per-command immutable ABBA choice from the existing explicit20s trace window.
#pragma once
#include <cstdint>
namespace hackios006 {
constexpr uint64_t kPhaseNs=5000000000ull,kDurationNs=4*kPhaseNs,kSettleNs=500000000ull;
struct Decision {
    uint64_t created=0,start=0,deadline=0,phaseBegin=0,phaseEnd=0;
    uint32_t generation=0,phase=255;
    bool armed=false,gmem=false;
};
inline Decision choose(uint64_t now,uint64_t start,uint64_t deadline,uint32_t generation) {
    Decision r;r.created=now;
    if(!generation||deadline<=start||deadline-start!=kDurationNs||now<start||now>=deadline)return r;
    r.start=start;r.deadline=deadline;r.generation=generation;r.phase=uint32_t((now-start)/kPhaseNs);
    r.phaseBegin=start+r.phase*kPhaseNs;r.phaseEnd=r.phaseBegin+kPhaseNs;r.armed=true;
    r.gmem=r.phase==1||r.phase==2;return r;
}
inline bool samePhase(const Decision& a,const Decision& b) {
    return a.armed==b.armed&&a.gmem==b.gmem&&a.generation==b.generation&&a.start==b.start&&a.deadline==b.deadline&&a.phase==b.phase;
}
inline bool settled(const Decision& d,uint64_t committed,uint64_t completed,bool mixed) {
    return d.armed&&!mixed&&d.created>=d.phaseBegin+kSettleNs&&committed>=d.created&&completed>=committed&&completed<d.phaseEnd;
}
}
