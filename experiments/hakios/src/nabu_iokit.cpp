// SPDX-License-Identifier: MIT
#include "nabu_transport.hpp"
#include <IOKit/IOKitLib.h>
#include <mach/mach_time.h>
#include <cerrno>
#include <cstring>
#include <IOSurface/IOSurfaceRef.h>

namespace hackios {
namespace {
class IokitApi final : public NativeApi {
    io_connect_t connection_;
    uint32_t selector_;
    mach_timebase_info_data_t timebase_{};
public:
    IokitApi(io_connect_t c,uint32_t selector):connection_(c),selector_(selector) {mach_timebase_info(&timebase_);}
    ~IokitApi() override {IOServiceClose(connection_);}
    int call(uint32_t method,const void* in,size_t n,void* out,size_t size) override {
        size_t actual=size;
        std::vector<uint64_t> packet((n+8+7)/8);
        auto* bytes=reinterpret_cast<uint8_t*>(packet.data());
        const uint32_t header[2]={0x4e544e4c,method};
        std::memcpy(bytes,header,8);if(n)std::memcpy(bytes+8,in,n);
        kern_return_t r=IOConnectCallStructMethod(connection_,selector_,bytes,n+8,out,size?&actual:nullptr);
        switch(r) {
        case KERN_SUCCESS:return actual==size?0:EIO;
        case kIOReturnNoMemory:case kIOReturnNoResources:case kIOReturnNoSpace:return ENOMEM;
        case kIOReturnBadArgument:return EINVAL;
        case kIOReturnTimeout:return ETIMEDOUT;
        case kIOReturnBusy:return EBUSY;
        case kIOReturnNotFound:return ENOENT;
        case kIOReturnUnsupported:return ENOTSUP;
        case kIOReturnNotPermitted:return EACCES;
        default:return EIO;
        }
    }
    int64_t nowNs() override {
        uint64_t t=mach_continuous_time();
        return int64_t(t/timebase_.denom*timebase_.numer+(t%timebase_.denom)*timebase_.numer/timebase_.denom);
    }
    int surface(uint32_t sid,Surface* out) override {
        IOSurfaceRef s=IOSurfaceLookup(sid);
        if(!s)return ENOENT;
        void* base=IOSurfaceGetBaseAddress(s);
        if(!base) {CFRelease(s);return EINVAL;}
        out->owner=reinterpret_cast<uintptr_t>(s);out->pixels=base;out->bytes=IOSurfaceGetAllocSize(s);
        out->rowBytes=IOSurfaceGetBytesPerRow(s);out->width=IOSurfaceGetWidth(s);out->height=IOSurfaceGetHeight(s);
        out->format=IOSurfaceGetPixelFormat(s);out->planes=IOSurfaceGetPlaneCount(s);
        return 0;
    }
    void releaseSurface(uintptr_t owner) override {CFRelease(reinterpret_cast<CFTypeRef>(owner));}
};
}
std::unique_ptr<NativeApi> openNativeApi(std::string* why) {
    io_service_t service=IOServiceGetMatchingService(MACH_PORT_NULL,IOServiceMatching("AGXAccelerator"));
    if(!service) {*why="Native AGXAccelerator is not available";return nullptr;}
    io_connect_t connection=0;
    // NativeAdrenoPublish.cpp serves only NativeAdrenoPluginOpenType.
    auto r=IOServiceOpen(service,mach_task_self(),0x4147,&connection);
    IOObjectRelease(service);
    if(r!=KERN_SUCCESS) {*why="Native AGXAccelerator user client open failed: "+std::to_string(r);return nullptr;}
    const uint32_t probe[2]={0x4e544e4c,0xffffffffu};
    for(uint32_t selector=0;selector<256;selector++) {
        if(IOConnectCallStructMethod(connection,selector,probe,sizeof(probe),nullptr,nullptr)==KERN_SUCCESS)
            return std::make_unique<IokitApi>(connection,selector);
    }
    IOServiceClose(connection);*why="No admitted native selector on accelerator connection";return nullptr;
}
}

namespace hakios::metal {
std::unique_ptr<Transport> openKernelGpu(std::string* why) {
    auto api=hackios::openNativeApi(why);
    if(!api)return nullptr;
    auto t=std::make_unique<hackios::NabuTransport>(std::move(api));
    if(t->initialize(why))return nullptr;
    return t;
}
}
