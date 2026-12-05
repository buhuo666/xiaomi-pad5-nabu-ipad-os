
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#import <IOSurface/IOSurfaceRef.h>
#include <mach/mach.h>
#include <atomic>
#include <cassert>
#include <functional>
#include <map>
#include <memory>
#include <mutex>
#include <string>
#include <tuple>
#include <vector>
struct NmbDevice {};
using Releaser=void (*)(void*,void*,uint64_t);
static std::atomic<unsigned> attempts{0},allocations{0},releases{0},live{0},injected{0};
static std::atomic<unsigned> expectedReleases{0};
static std::function<void()> releaseHook;
static thread_local std::string errorText;
static std::string injectedError;
static NSString *logged;
static std::atomic<uint64_t> gSurfaceImportsMade,gSurfaceImportsReleased;
static NmbDevice *gDevice;
struct Import {
 Releaser release;void *context,*pointer;uint64_t length;
 Import(Releaser r,void *c,void *p,uint64_t n):release(r),context(c),pointer(p),length(n){++allocations;++live;}
 ~Import(){--live;++releases;release(context,pointer,length);
  if(releaseHook){auto hook=std::move(releaseHook);releaseHook={};hook();}}
};
struct NmbBuffer {std::shared_ptr<Import> owner;};
static NmbBuffer *nmb_buffer_new_no_copy_releasing(NmbDevice*,void *p,uint64_t n,uint64_t,Releaser release,void *context) {
 ++attempts;assert(releases>=expectedReleases);
 unsigned remaining=injected;
 while(remaining&&!injected.compare_exchange_weak(remaining,remaining-1)){}
 if(remaining){errorText=injectedError;return nullptr;}
 return new NmbBuffer{std::make_shared<Import>(release,context,p,n)};
}
static void nmb_buffer_release(NmbBuffer *p){delete p;}
static NSString *lastError(){return [NSString stringWithUTF8String:errorText.c_str()];}
static void releaseSurface(void *context,void*,uint64_t){++gSurfaceImportsReleased;CFRelease((IOSurfaceRef)context);}
#define NBLOG(...) do{logged=[NSString stringWithFormat:__VA_ARGS__];}while(0)
@interface NBBuffer : NSObject
@property(nonatomic) NmbBuffer *handle;
@property(nonatomic) MTLResourceOptions options;
@property(nonatomic) IOSurfaceRef importedSurface;
@end
@implementation NBBuffer
- (void)dealloc {nmb_buffer_release(_handle);}
@end
@interface TextureOwner : NSObject
@property(nonatomic,strong) NBBuffer *buffer;
@end
@implementation TextureOwner
@end
static uint64_t fakeNow=1000000;
static uint64_t nowUs(){return fakeNow;}
#include "NativeMetalSurfaceImports.inc"

static IOSurfaceRef makeSurface() {
 return IOSurfaceCreate((__bridge CFDictionaryRef)@{(id)kIOSurfaceWidth:@64,(id)kIOSurfaceHeight:@64,
  (id)kIOSurfaceBytesPerElement:@4,(id)kIOSurfaceBytesPerRow:@256,(id)kIOSurfacePixelFormat:@0x42475241});
}
static NBBuffer *get(IOSurfaceRef s){assert(s);return surfaceBuffer(s,IOSurfaceGetBaseAddress(s),IOSurfaceGetAllocSize(s));}
static void reset() {
 trimHeldImports(true);assert(!live&&gHeldImports.empty());
 {std::lock_guard<std::mutex> lock(gSurfaceImportLock);[gSurfaceImports removeAllObjects];}
 fakeNow=1000000;
 attempts=allocations=releases=injected=expectedReleases=0;gSurfaceImportsMade=gSurfaceImportsReleased=0;
 logged=nil;releaseHook={};injectedError.clear();
}
static void expired_before_allocate() {
 reset();
 @autoreleasepool {IOSurfaceRef first=makeSurface();assert(get(first));CFRelease(first);}
 assert(live==1);expectedReleases=1;fakeNow+=500000;
 // Release re-enters the real cache function; it would deadlock under its mutex.
 releaseHook=[]{native_bridge_metal_trim_surface_imports();};
 @autoreleasepool {IOSurfaceRef second=makeSurface();assert(get(second));assert(attempts==2&&releases==1);CFRelease(second);}
 native_bridge_metal_trim_surface_imports();assert(releases==2&&live==0);
}
static void device_oom_drops_only_cache() {
 reset();IOSurfaceRef first=makeSurface();
 @autoreleasepool {assert(get(first));}
 assert(CFGetRetainCount(first)>1&&live==1);
 injected=1;injectedError="no-copy buffer: OutOfMemory(Device)";
 releaseHook=[]{native_bridge_metal_trim_surface_imports();errorText="changed by release";};
 @autoreleasepool {IOSurfaceRef second=makeSurface();assert(get(second));assert(attempts==3&&releases==1&&live==1);CFRelease(second);}
 assert(CFGetRetainCount(first)==1);CFRelease(first);native_bridge_metal_trim_surface_imports();assert(!live&&releases==2);
}
static void texture_and_pending_command_survive() {
 reset();IOSurfaceRef first=makeSurface(),second=makeSurface();
 TextureOwner *texture=[TextureOwner new];std::shared_ptr<Import> pending;
 @autoreleasepool {texture.buffer=get(first);pending=texture.buffer.handle->owner;}
 injected=2;injectedError="no-copy buffer: OutOfMemory(Device)";
 @autoreleasepool {assert(!get(second));}
 assert(attempts==3&&allocations==1&&releases==0&&live==1&&gHeldImports.empty());
 assert([logged hasSuffix:@"no-copy buffer: OutOfMemory(Device)"]);
 @autoreleasepool {texture=nil;}
 assert(releases==0&&live==1); // fake runtime pending job owns the import, beyond NBBuffer lifetime
 pending.reset();assert(releases==1&&!live);
 assert(CFGetRetainCount(first)==1&&CFGetRetainCount(second)==1);CFRelease(first);CFRelease(second);
}
static void exact_failure_and_single_retry() {
 for(const char *reason:{"no-copy buffer: OutOfMemory(Host)","no-copy buffer: InvalidExternalHandle"}) {
  reset();IOSurfaceRef first=makeSurface(),second=makeSurface();@autoreleasepool{assert(get(first));}
  injected=3;injectedError=reason;
  @autoreleasepool{assert(!get(second));}
  assert(attempts==2&&live==1&&releases==0&&gHeldImports.size()==1);
  assert([logged hasSuffix:[NSString stringWithUTF8String:reason]]&&CFGetRetainCount(second)==1);
  CFRelease(first);CFRelease(second);native_bridge_metal_trim_surface_imports();
 }
 reset();IOSurfaceRef s=makeSurface();injected=3;injectedError="no-copy buffer: OutOfMemory(Device)";
 @autoreleasepool{assert(!get(s));}
 assert(attempts==2&&allocations==0&&injected==1&&CFGetRetainCount(s)==1);CFRelease(s);
}
static void concurrent_cache_recheck() {
 reset();IOSurfaceRef s=makeSurface();
 @autoreleasepool {
  NSMutableArray<NBBuffer*> *owners=[NSMutableArray array];
  dispatch_apply(64,dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0),^(size_t i){
   (void)i;@autoreleasepool{NBBuffer *b=get(s);assert(b);@synchronized(owners){[owners addObject:b];}}
  });
  assert(attempts==1&&allocations==1&&owners.count==64);
  for(NBBuffer *b in owners)assert(b==owners[0]);
 }
 CFRelease(s);native_bridge_metal_trim_surface_imports();assert(releases==1&&!live);
}
static void reentrant_creator_wins_oom_gap() {
 reset();IOSurfaceRef first=makeSurface(),target=makeSurface();@autoreleasepool{assert(get(first));}
 injected=1;injectedError="no-copy buffer: OutOfMemory(Device)";
 NBBuffer *winner=nil;
 releaseHook=[&]{@autoreleasepool{winner=get(target);assert(winner);}};
 @autoreleasepool{NBBuffer *answer=get(target);assert(answer&&answer==winner);}
 assert(attempts==3&&allocations==2&&releases==1); // old + failed + racing winner; no duplicate retry import
 winner=nil;CFRelease(first);CFRelease(target);native_bridge_metal_trim_surface_imports();assert(!live&&releases==2);
}

static void idle_reuse_and_expiry() {
 reset();IOSurfaceRef s=makeSurface();const auto id=IOSurfaceGetID(s);mach_port_t port=IOSurfaceCreateMachPort(s);
 @autoreleasepool{assert(get(s));}CFRelease(s);trimHeldImports(false);assert(live==1);
 for(unsigned n=0;n<12;n++){
  fakeNow+=20000;@autoreleasepool{IOSurfaceRef looked=IOSurfaceLookupFromMachPort(port);assert(looked&&IOSurfaceGetID(looked)==id);assert(get(looked));CFRelease(looked);}
  trimHeldImports(false);assert(allocations==1&&live==1);
 }
 fakeNow+=499999;trimHeldImports(false);assert(live==1);
 fakeNow++;trimHeldImports(false);assert(live==0&&releases==1);
 mach_port_deallocate(mach_task_self(),port);
}
static void idle_bounds() {
 reset();
 for(unsigned n=0;n<20;n++){
  fakeNow++;@autoreleasepool{IOSurfaceRef s=makeSurface();assert(get(s));CFRelease(s);}
  trimHeldImports(false);assert(gHeldImports.size()<=16);
 }
 assert(live==16&&releases==4);trimHeldImports(true);assert(!live);
 reset();
 // Bridge allocation is mocked: synthetic lengths exercise the cache budget,
 // never map or access this length through the small IOSurface.
 for(unsigned n=0;n<5;n++){
  fakeNow++;@autoreleasepool{IOSurfaceRef s=makeSurface();assert(surfaceBuffer(s,IOSurfaceGetBaseAddress(s),24u*1024u*1024u));CFRelease(s);}
  trimHeldImports(false);assert(gHeldImports.size()<=2);
 }
 assert(live==2&&releases==3);native_bridge_metal_trim_surface_imports();assert(!live);
}
int main(){@autoreleasepool{
 idle_reuse_and_expiry();idle_bounds();

 expired_before_allocate();device_oom_drops_only_cache();texture_and_pending_command_survive();
 exact_failure_and_single_retry();concurrent_cache_recheck();reentrant_creator_wins_oom_gap();reset();
 puts("PASS: actual ARC/IOSurface idle reuse, expiry, bytes/count caps, explicit trim, pressure/OOM, lock-free release, owners, concurrency and racing creators");
}return 0;}
