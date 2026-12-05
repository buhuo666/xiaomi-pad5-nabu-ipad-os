// Exact per-transport fence completion for memoryless allocations outside tracing.
// Bounded storage, no GPU waits or retained GPU objects. An unrepresentable use makes
// that allocation ineligible until destruction. Handle/key collisions never imply completion.
#include <atomic>
#include <cstdint>
#include <cstring>
#include <mutex>
namespace {
constexpr unsigned N=256,M=512,W=N/64,Probe=4;
struct B {const void*t=nullptr;uint64_t rid=0;uint32_t h=0,pending=0;bool used=false,unknown=false;};
struct F {const void*t=nullptr;uint64_t ep=0,f=0,bits[W]={};};
B buffers[N];F fences[M];std::mutex lock;std::atomic<unsigned> active{0};
unsigned hash(const void*t,uint64_t a){uint64_t x=(uintptr_t(t)>>4)^a;x^=x>>33;x*=0xff51afd7ed558ccdULL;return unsigned(x^(x>>32));}
int buf(const void*t,uint32_t h,int*hole=nullptr){
 unsigned base=hash(t,h);for(unsigned i=0;i<Probe;i++){unsigned j=(base+i)&(N-1);auto&b=buffers[j];
  if(b.t==t&&b.h==h)return int(j);if(!b.t&&hole&&*hole<0)*hole=int(j);}return -1;
}
int fen(const void*t,uint64_t ep,uint64_t f,int*hole=nullptr){
 unsigned base=hash(t,f^(ep*0x9e3779b97f4a7c15ULL));for(unsigned i=0;i<Probe;i++){unsigned j=(base+i)&(M-1);auto&z=fences[j];
  if(z.t==t&&z.ep==ep&&z.f==f)return int(j);if(!z.t&&hole&&*hole<0)*hole=int(j);}return -1;
}
}
#define API extern "C" __attribute__((visibility("hidden")))
API void h020enroll(const void*t,uint32_t h,uint64_t rid){
 if(!t||!rid)return;std::lock_guard<std::mutex> g(lock);int hole=-1,j=buf(t,h,&hole);
 if(j>=0){if(buffers[j].rid!=rid)buffers[j].unknown=true;return;}
 if(hole<0)return;buffers[hole]={t,rid,h,0,false,false};active.fetch_add(1,std::memory_order_release);
}
API void h020submitted(const void*t,uint64_t ep,uint64_t f,const void*first,unsigned count,unsigned stride,int success){
 if(!active.load(std::memory_order_acquire)||!first||!count)return;
 std::lock_guard<std::mutex> g(lock);int z=-1,empty=-1;bool searched=false;
 for(unsigned i=0;i<count;i++){uint32_t h;memcpy(&h,(const char*)first+size_t(i)*stride,sizeof(h));int j=buf(t,h);if(j<0)continue;auto&b=buffers[j];
  if(!success||!f){b.unknown=true;continue;}if(b.unknown)continue;
  if(!searched){z=fen(t,ep,f,&empty);searched=true;if(z<0&&empty>=0){z=empty;fences[z]={t,ep,f,{}};}}
  if(z<0){b.unknown=true;continue;}
  uint64_t bit=uint64_t(1)<<(j%64);auto&word=fences[z].bits[j/64];if(!(word&bit)){b.pending++;word|=bit;}b.used=true;
 }
}
API void h020completed(const void*t,uint64_t ep,uint64_t f){
 if(!active.load(std::memory_order_acquire))return;std::lock_guard<std::mutex> g(lock);int z=fen(t,ep,f);if(z<0)return;
 auto&slot=fences[z];for(unsigned w=0;w<W;w++){uint64_t b=slot.bits[w];while(b){unsigned j=w*64+unsigned(__builtin_ctzll(b));auto&v=buffers[j];
  if(v.t==t&&v.pending)v.pending--;else v.unknown=true;b&=b-1;}}
 slot={};
}
API void h020drop(const void*t,uint32_t h){
 if(!active.load(std::memory_order_acquire))return;std::lock_guard<std::mutex> g(lock);int j=buf(t,h);if(j<0)return;
 auto&b=buffers[j];if(b.pending){
  uint64_t bit=uint64_t(1)<<(j%64);for(auto&z:fences)if(z.t==t&&(z.bits[j/64]&bit)){
   z.bits[j/64]&=~bit;uint64_t any=0;for(auto w:z.bits)any|=w;if(!any)z={};}
 }b={};active.fetch_sub(1,std::memory_order_release);
}
API int h020ready020(const void*t,uint32_t h,uint64_t rid){
 if(!active.load(std::memory_order_acquire))return 0;std::lock_guard<std::mutex> g(lock);int j=buf(t,h);if(j<0)return 0;
 auto&b=buffers[j];return b.rid==rid&&b.used&&!b.unknown&&!b.pending;
}

API unsigned h053trackerReason(const void*t,uint32_t h,uint64_t rid){
 if(!active.load(std::memory_order_acquire))return 8;std::lock_guard<std::mutex> g(lock);int j=buf(t,h);if(j<0)return 8;
 auto&b=buffers[j];return (b.rid!=rid?8u:0u)|(b.unknown?16u:0u)|(!b.used?32u:0u)|(b.pending?64u:0u);
}
