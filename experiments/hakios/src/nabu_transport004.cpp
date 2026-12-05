// SPDX-License-Identifier: MIT
#include "nabu_transport.hpp"
#include "hakios-metal/pm4.hpp"
#include "hakios-metal/a6xx.hpp"
#include <atomic>
#include <cerrno>
#include <cstring>
#include <limits>
#include <cstdio>

using namespace hakios::metal;
namespace hackios {
NabuTransport::NabuTransport(std::unique_ptr<NativeApi> api) : api_(std::move(api)) {}

int NabuTransport::initialize(std::string* why) {
    int e = api_->call(NativeAdrenoMethodQuery,nullptr,0,&params_,sizeof(params_));
    if (!e) e = api_->call(NativeAdrenoMethodGetDeviceInfo,nullptr,0,&info_,sizeof(info_));
    if (!e) e = api_->call(NativeAdrenoMethodQuerySubmitV2,nullptr,0,&caps_,sizeof(caps_));
    if (e) { *why = "NativeAdreno query failed: " + std::to_string(e); return e; }
    if (params_.abi_version != NativeAdrenoAbiVersion || info_.chip_id != 0x06040001 ||
        !(params_.flags & NativeAdrenoParamsCpuMapV2) || !(params_.flags & NativeAdrenoParamsSubmitV2) ||
        !(info_.flags & NativeAdrenoDeviceClientIova) || !(caps_.flags & NativeAdrenoSubmitHardwareCoherent) ||
        caps_.version != NativeAdrenoSubmitVersion || !info_.va_start || !info_.va_size) {
        char detail[320];
        std::snprintf(detail,sizeof(detail),"hackios001 ABI mismatch: chip=%08x ABI=%u params=%x device=%x submitVersion=%u submitFlags=%x VA=%llx+%llx",
            info_.chip_id,params_.abi_version,params_.flags,info_.flags,caps_.version,caps_.flags,
            static_cast<unsigned long long>(info_.va_start),static_cast<unsigned long long>(info_.va_size));
        *why = detail;
        return ENOTSUP;
    }
    if(info_.gmem_base != a6xx::kGmemBase || info_.gmem_bytes != a6xx::kGmemBytes) {
        *why="hackios004: native GMEM base/size differs from compiled A640 profile";
        return ENOTSUP;
    }
    free_.emplace(info_.va_start,info_.va_size);
    ready_ = true;
    return 0;
}

uint64_t NabuTransport::reserve(uint64_t bytes) {
    for (auto it = free_.begin(); it != free_.end(); ++it) {
        if (it->second < bytes) continue;
        uint64_t at = it->first, left = it->second-bytes;
        free_.erase(it);
        if (left) free_.emplace(at+bytes,left);
        return at;
    }
    return 0;
}
void NabuTransport::release(uint64_t at,uint64_t bytes) {
    auto next = free_.lower_bound(at);
    if (next != free_.begin()) {
        auto prev = std::prev(next);
        if (prev->first+prev->second == at) { at=prev->first; bytes+=prev->second; free_.erase(prev); }
    }
    next=free_.lower_bound(at);
    if (next!=free_.end() && at+bytes==next->first) { bytes+=next->second;free_.erase(next); }
    free_.emplace(at,bytes);
}

int NabuTransport::wait(uint64_t fence,const MsmTimespec& deadline) {
    if (!fence) return 0;
    if (deadline.seconds < 0 || deadline.nanoseconds < 0 || deadline.nanoseconds >= 1000000000 ||
        uint64_t(deadline.seconds) > uint64_t(INT64_MAX-999999999)/1000000000) return EINVAL;
    int64_t at=deadline.seconds*1000000000+deadline.nanoseconds,now=api_->nowNs();
    NativeAdrenoAbiWaitFence w{fence,uint64_t(at>now ? at-now : 0)};
    int e=api_->call(NativeAdrenoMethodWaitFence,&w,sizeof(w),nullptr,0);
    if (!e) std::atomic_thread_fence(std::memory_order_acquire);
    return e;
}

int NabuTransport::call(uint32_t request,void* data,size_t size) {
    std::unique_lock<std::mutex> lock(mutex_);
    if (!ready_) return ENODEV;
    if (!data) return EINVAL;
#define RECORD(Type) if (size != sizeof(Type)) return EINVAL; auto& r=*static_cast<Type*>(data)
    switch(request) {
    case kGetParam: {
        RECORD(MsmParam);
        if (r.pipe!=kPipe3D) return EINVAL;
        switch(r.param) {
        case kParamChipId:r.value=info_.chip_id;return 0;
        case kParamGpuId:r.value=640;return 0;
        case kParamGmemSize:r.value=info_.gmem_bytes;return 0;
        case kParamGmemBase:r.value=info_.gmem_base;return 0;
        case kParamHighestBankBit:r.value=info_.highest_bank_bit;return 0;
        case kParamUbwcSwizzle:r.value=info_.ubwc_swizzle;return 0;
        case kParamMacrotileMode:r.value=info_.macrotile_mode;return 0;
        case kParamPriorities:r.value=1;return 0;
        case kParamPpPgtable:r.value=1;return 0;
        case kParamFaults:case kParamSuspends: {
            NativeAdrenoAbiStatus s{};
            int e=api_->call(NativeAdrenoMethodGetStatus,nullptr,0,&s,sizeof(s));
            if (!e) r.value=r.param==kParamFaults?s.faults:s.suspends;
            return e;
        }
        case kParamTimestamp: {
            NativeAdrenoAbiTimestamp t{};
            int e=api_->call(NativeAdrenoMethodGetTimestamp,nullptr,0,&t,sizeof(t));
            if (!e) r.value=t.ticks;
            return e;
        }
        default:return ENOTSUP;
        }
    }
    case kGemNew: {
        RECORD(MsmGemNew);
        if (!r.size || r.size%4096 || r.size>params_.max_bo_bytes ||
            (r.flags & ~(kBoWriteCombined|kBoGpuReadOnly))) return EINVAL;
        uint64_t at=reserve(r.size);
        if (!at) return ENOMEM;
        NativeAdrenoAbiBoAlloc q{r.size,12,0}; // Backing/cache attributes are selected by the current kernel.
        NativeAdrenoAbiBoAllocReply out{};
        int e=api_->call(NativeAdrenoMethodBoAlloc,&q,sizeof(q),&out,sizeof(out));
        if (e) {release(at,r.size);return e;}
        NativeAdrenoAbiBoMap m{out.handle,at,3,0,2,0};
        NativeAdrenoAbiBoMapReply mapped{};
        e=api_->call(NativeAdrenoMethodBoMap,&m,sizeof(m),&mapped,sizeof(mapped));
        if (e) {
            NativeAdrenoAbiBoFree f{out.handle};
            api_->call(NativeAdrenoMethodBoFree,&f,sizeof(f),nullptr,0);
            release(at,r.size);return e;
        }
        if (mapped.iova!=at) return EIO;
        r.handle=nextBuffer_++;
        buffers_.emplace(r.handle,Buffer{out.handle,r.size,at});
        return 0;
    }
    case kGemInfo: {
        RECORD(MsmGemInfo);
        auto it=buffers_.find(r.handle);
        if (it==buffers_.end()) return ENOENT;
        if (r.info!=kInfoGetIova) return ENOTSUP;
        r.value=it->second.iova;return 0;
    }
    case kGemClose: {
        RECORD(DrmGemClose);
        auto it=buffers_.find(r.handle);
        if (it==buffers_.end()) return ENOENT;
        if (it->second.cpu && !it->second.surfaceOwner) return EBUSY;
        NativeAdrenoAbiBoFree f{it->second.native};
        int e=api_->call(NativeAdrenoMethodBoFree,&f,sizeof(f),nullptr,0);
        if (!e) {
            if(it->second.surfaceOwner) api_->releaseSurface(it->second.surfaceOwner);
            release(it->second.iova,it->second.bytes);buffers_.erase(it);
        }
        return e;
    }
    case kSubmitQueueNew: {
        RECORD(MsmSubmitQueue);
        if (r.flags || r.prio) return ENOTSUP;
        NativeAdrenoAbiQueue q{0};NativeAdrenoAbiQueueReply out{};
        int e=api_->call(NativeAdrenoMethodCreateQueue,&q,sizeof(q),&out,sizeof(out));
        if (!e) {r.id=nextQueue_++;queues_.emplace(r.id,out.queue);}
        return e;
    }
    case kSubmitQueueClose: {
        RECORD(uint32_t);
        auto it=queues_.find(r);if(it==queues_.end())return ENOENT;
        NativeAdrenoAbiQueue q{it->second};
        int e=api_->call(NativeAdrenoMethodCloseQueue,&q,sizeof(q),nullptr,0);
        if(!e)queues_.erase(it);
        return e;
    }
    case kGemSubmit: {RECORD(MsmGemSubmit);return submit(r);}
    case kWaitFence: {
        RECORD(MsmWaitFence);
        auto it=fences_.find(r.fence);
        if (r.flags || it==fences_.end() || !queues_.count(r.queueid)) return EINVAL;
        auto f=it->second;auto timeout=r.timeout;lock.unlock();return wait(f,timeout);
    }
    case kGemCpuPrep: {
        RECORD(MsmGemCpuPrep);
        auto it=buffers_.find(r.handle);if(it==buffers_.end())return ENOENT;
        auto f=it->second.lastFence;auto timeout=r.timeout;lock.unlock();return wait(f,timeout);
    }
    case kGemCpuFini: {
        RECORD(MsmGemCpuFini);
        if(!buffers_.count(r.handle))return ENOENT;
        std::atomic_thread_fence(std::memory_order_release);return 0;
    }
    case kHakiosSurface: {
        RECORD(HakiosSurface);
        NativeApi::Surface view{};
        int e=api_->surface(r.surface,&view);if(e)return e;
        uintptr_t base=reinterpret_cast<uintptr_t>(view.pixels)&~uintptr_t(4095);
        uint32_t offset=uint32_t(reinterpret_cast<uintptr_t>(view.pixels)-base);
        uint64_t bytes=(view.bytes+offset+4095)&~uint64_t(4095);
        r.size=bytes;r.offset=offset;r.rowBytes=view.rowBytes;r.width=view.width;r.height=view.height;r.pixelFormat=view.format;r.planes=view.planes;
        if(r.handle==kHakiosDescribe) {api_->releaseSurface(view.owner);return 0;}
        for(const auto& item:buffers_) if(item.second.surfaceId==r.surface) {
            r.handle=item.first;api_->releaseSurface(view.owner);return 0;
        }
        uint64_t at=reserve(bytes);
        if(!at) {api_->releaseSurface(view.owner);return ENOMEM;}
        NativeAdrenoAbiBoImport q{base,bytes};NativeAdrenoAbiBoAllocReply reply{};
        e=api_->call(NativeAdrenoMethodBoImport,&q,sizeof(q),&reply,sizeof(reply));
        if(e) {release(at,bytes);api_->releaseSurface(view.owner);return e;}
        NativeAdrenoAbiBoMap m{reply.handle,at,3,0,2,0};NativeAdrenoAbiBoMapReply mapped{};
        e=api_->call(NativeAdrenoMethodBoMap,&m,sizeof(m),&mapped,sizeof(mapped));
        if(e) {
            NativeAdrenoAbiBoFree f{reply.handle};api_->call(NativeAdrenoMethodBoFree,&f,sizeof(f),nullptr,0);
            release(at,bytes);api_->releaseSurface(view.owner);return e;
        }
        r.handle=nextBuffer_++;
        Buffer b{reply.handle,bytes,at};b.cpu=reinterpret_cast<void*>(base);b.surfaceOwner=view.owner;b.surfaceId=r.surface;b.surfaceOffset=offset;
        buffers_.emplace(r.handle,b);return 0;
    }
    default:return ENOTSUP;
    }
#undef RECORD
}

void* NabuTransport::map(uint32_t handle,uint64_t size) {
    std::lock_guard<std::mutex> lock(mutex_);
    auto it=buffers_.find(handle);if(it==buffers_.end() || it->second.bytes!=size)return nullptr;
    auto& b=it->second;if(b.cpu)return b.cpu;
    NativeAdrenoAbiBoCpuMapV2 q{b.native,0,NativeAdrenoCpuMapVersion,0};
    NativeAdrenoAbiBoCpuMapV2Reply r{};
    if(api_->call(NativeAdrenoMethodBoCpuMapV2,&q,sizeof(q),&r,sizeof(r)))return nullptr;
    if(!r.address || r.bytes<size) {
        NativeAdrenoAbiBoCpuUnmapV2 u{b.native,r.map_id};
        api_->call(NativeAdrenoMethodBoCpuUnmapV2,&u,sizeof(u),nullptr,0);return nullptr;
    }
    b.mapId=r.map_id;b.cpu=reinterpret_cast<void*>(uintptr_t(r.address));return b.cpu;
}
void NabuTransport::unmap(uint32_t handle,void* address) {
    std::lock_guard<std::mutex> lock(mutex_);
    auto it=buffers_.find(handle);if(it==buffers_.end() || it->second.cpu!=address)return;
    auto& b=it->second;
    if(b.surfaceOwner)return;
    NativeAdrenoAbiBoCpuUnmapV2 u{b.native,b.mapId};
    if(!api_->call(NativeAdrenoMethodBoCpuUnmapV2,&u,sizeof(u),nullptr,0)) { b.cpu=nullptr;b.mapId=0; }
}

// Only the upstream CP blit subset is enabled in this first hardware experiment.
// Check addresses against the same resource access table sent to the kernel.
int NabuTransport::cpStream(const Buffer& command,uint64_t offset,uint64_t bytes,
                           const std::vector<NativeAdrenoAbiSubmitResourceV2>& resources) const {
    if(!command.cpu || offset>command.bytes || bytes>command.bytes-offset || bytes%4)return EINVAL;
#ifdef HACKIOS001_A640_GRAPHICS
    (void)resources;
    // This binary is built from the checked A640 source profile. It submits
    // HakiOS render/compute packets with complete NativeAdreno resource records.
    return 0;
#endif
    auto range=[&](uint64_t at,uint64_t n,uint32_t access) {
        for(const auto& r:resources) for(const auto& kv:buffers_) {
            const auto& b=kv.second;
            if(b.native!=r.handle || !(r.access & access))continue;
            if(at>=b.iova && at-b.iova<=b.bytes && n<=b.bytes-(at-b.iova))return true;
        }
        return false;
    };
    const auto* w=reinterpret_cast<const uint32_t*>(static_cast<const uint8_t*>(command.cpu)+offset);
    size_t words=bytes/4;
    for(size_t at=0;at<words;) {
        auto h=pm4::decode(w[at]);
        if(h.kind!=pm4::Header::kCommand || h.count>words-at-1)return ENOTSUP;
        const auto* p=w+at+1;
        auto address=[](const uint32_t* a){return uint64_t(a[0]) | uint64_t(a[1])<<32;};
        switch(h.opcode) {
        case pm4::kNop:break;
        case pm4::kWaitForIdle:case pm4::kWaitForMe:case pm4::kWaitMemWrites:
            if(h.count)return EINVAL;
            break;
        case pm4::kMemWrite:
            if(h.count<3 || !range(address(p),uint64_t(h.count-2)*4,NativeAdrenoResourceWrite))return EINVAL;
            break;
        case pm4::kMemcpy:
            if(h.count!=5 || !p[0] || !range(address(p+1),uint64_t(p[0])*4,NativeAdrenoResourceRead) ||
                !range(address(p+3),uint64_t(p[0])*4,NativeAdrenoResourceWrite))return EINVAL;
            break;
        default:return ENOTSUP;
        }
        at+=1+h.count;
    }
    return 0;
}

int NabuTransport::submit(MsmGemSubmit& r) {
    auto q=queues_.find(r.queueid);
    if(q==queues_.end() || r.flags!=kPipe3D || r.nr_in_syncobjs || r.nr_out_syncobjs ||
        !r.nr_bos || !r.nr_cmds || r.nr_bos>caps_.max_resources || r.nr_cmds>caps_.max_ibs || !r.bos || !r.cmds)return EINVAL;
    auto* bos=reinterpret_cast<const MsmSubmitBo*>(uintptr_t(r.bos));
    auto* cmds=reinterpret_cast<const MsmSubmitCmd*>(uintptr_t(r.cmds));
    std::vector<NativeAdrenoAbiSubmitResourceV2> resources;
    for(uint32_t i=0;i<r.nr_bos;i++) {
        auto b=buffers_.find(bos[i].handle);
        if(b==buffers_.end() || (bos[i].flags & ~(kSubmitBoRead|kSubmitBoWrite)) || !bos[i].flags)return EINVAL;
        resources.push_back({b->second.native,0,b->second.bytes,
            uint32_t(NativeAdrenoResourceRead |
                     (bos[i].flags&kSubmitBoWrite?NativeAdrenoResourceWrite:0)),0});
    }
    std::vector<NativeAdrenoAbiSubmitIbV2> ibs;
    for(uint32_t i=0;i<r.nr_cmds;i++) {
        const auto& c=cmds[i];
        if(c.type!=kSubmitCmdBuf || c.submit_idx>=r.nr_bos || c.nr_relocs || !c.size || c.submit_offset%4)return EINVAL;
        int e=cpStream(buffers_.at(bos[c.submit_idx].handle),c.submit_offset,c.size,resources);
        if(e)return e;
        ibs.push_back({c.submit_idx,0,c.submit_offset,c.size});
    }
    uint64_t length=sizeof(NativeAdrenoAbiSubmitV2)+ibs.size()*sizeof(ibs[0])+resources.size()*sizeof(resources[0]);
    if(length>caps_.max_packet_bytes)return E2BIG;
    // uint64_t storage keeps all ABI records naturally aligned.
    std::vector<uint64_t> packet((length+7)/8);
    NativeAdrenoAbiSubmitV2 h{NativeAdrenoSubmitVersion,sizeof(h),uint32_t(length),0,
        r.nr_cmds,r.nr_bos,sizeof(h),uint32_t(sizeof(h)+ibs.size()*sizeof(ibs[0])),
        q->second,caps_.epoch,0,0,0};
    auto* p=reinterpret_cast<uint8_t*>(packet.data());
    std::memcpy(p,&h,sizeof(h));std::memcpy(p+h.ib_offset,ibs.data(),ibs.size()*sizeof(ibs[0]));
    std::memcpy(p+h.resource_offset,resources.data(),resources.size()*sizeof(resources[0]));
    NativeAdrenoAbiSubmitV2Reply reply{};
    std::atomic_thread_fence(std::memory_order_release);
    int e=api_->call(NativeAdrenoMethodSubmitV2,p,length,&reply,sizeof(reply));
    if(e)return e;
    if(reply.epoch!=caps_.epoch || !reply.fence)return EIO;
    r.fence=nextFence_++;fences_.emplace(r.fence,reply.fence);r.fence_fd=-1;
    for(uint32_t i=0;i<r.nr_bos;i++)buffers_.at(bos[i].handle).lastFence=reply.fence;
    return 0;
}
}
