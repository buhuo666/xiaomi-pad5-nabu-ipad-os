#include "life.h"
#include <atomic>
#include <cstring>
#include <cstdlib>
#include <mutex>
#include <map>
#include <set>
#include <unistd.h>
#include <mach/mach_time.h>
#include <cerrno>
namespace {
constexpr uint64_t base=0x48540000u;
std::atomic<uint64_t> until{0},ids{0};std::atomic<unsigned> generation{0};
thread_local uint64_t descid=0;thread_local unsigned descgen=0;
using Key=std::pair<uintptr_t,uint32_t>;std::mutex serial;
std::map<Key,LBo17> owned;
using Fence=std::pair<uint64_t,uint64_t>;
std::map<uint64_t,std::set<Fence>> uses018;std::set<Fence> done018;
std::atomic<unsigned> mode018{0};
void emit(uint64_t id,unsigned stage,uint64_t a,uint64_t b){
    unsigned mode=mode018.load();if(mode==3||mode==4||mode==7||mode==8||mode==11||mode==12)return;int saved=errno;
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
    (void)syscall(179,0x31ca81fcull,id,base+stage,a,b);
#pragma clang diagnostic pop
    errno=saved;
}
uint64_t pack(uint32_t hi,uint32_t lo){return (uint64_t(hi)<<32)|lo;}
}
uint64_t l17us(){static const mach_timebase_info_data_t t=[](){mach_timebase_info_data_t v;mach_timebase_info(&v);return v;}();
    return (uint64_t)((__uint128_t)mach_absolute_time()*t.numer/(t.denom*1000ull));}
void l17publish(uint64_t start,uint64_t end,unsigned g){
    static const bool allowed=[](){auto n=getprogname();return n&&(!strcmp(n,"com.apple.WebKit.GPU")||(!strcmp(n,"texlife017probe")||(!strcmp(n,"pool018probe")||(!strcmp(n,"pool019probe")||!strcmp(n,"pool020probe")))));}();
    unsigned mode=0;uint64_t length=end-start;
    if(allowed&&g&&end>start&&length>=19018000000ull&&length<=19029000000ull&&(length-19018000000ull)%1000000ull==0)mode=unsigned((length-19018000000ull)/1000000ull)+1;
    if(!allowed||!g||end<=start||(!mode&&length!=19017000000ull))g=0;
    if(generation.load()==g)return;
    std::lock_guard<std::mutex> guard(serial);
    generation.store(0);owned.clear();uses018.clear();done018.clear();mode018.store(mode);until.store(g?end/1000:0);generation.store(g);
    if(g)emit(0,1,g,start/1000);
}
unsigned l17active(){unsigned g=generation.load(std::memory_order_acquire);return g&&l17us()<until.load()?g:0;}
LDesc17 l17desc(unsigned g,uint32_t w,uint32_t h,uint32_t fmt,uint32_t type,uint32_t depth,uint32_t arr,uint32_t levels,uint32_t samples,uint32_t usage,uint32_t storage,uint32_t options){
    if(!g||g!=l17active())return {};
    LDesc17 x{++ids,descid,g,descgen,0};descid=x.id;descgen=g;
    emit(x.id,2,pack(w,h),pack(fmt,type));emit(x.id,3,pack(depth,arr),pack(levels,samples));emit(x.id,4,pack(usage,storage),pack(g,options));return x;
}
void l17core(uint32_t fmt,uint32_t type,uint32_t usage,uint32_t compressed){if(descid && l17active()==descgen)emit(descid,16,pack(fmt,type),pack(usage,compressed));}
void l17end(LDesc17*x){if(x->id){if(l17active()==x->gen)emit(x->id,5,x->ok,x->gen);descid=x->prev;descgen=x->priorGen;}}
LBo17 l17spawn(uint64_t bytes,uint32_t flags){if(!descid||descgen!=l17active())return {};
    LBo17 b{++ids,descgen};emit(b.id,6,descid,bytes);emit(b.id,7,b.gen,flags);return b;}
void l17bind(LBo17 b,const void*t,uint32_t k){if(!b.id||b.gen!=l17active())return;
    std::lock_guard<std::mutex> g(serial);if(generation.load()!=b.gen)return;
    if(owned.size()>=65536||!owned.emplace(Key{(uintptr_t)t,k},b).second)emit(b.id,19,b.gen,1);}
LBo17 l17get(const void*t,uint32_t k){unsigned gen=l17active();if(!gen)return {};
    std::lock_guard<std::mutex> g(serial);auto it=owned.find({(uintptr_t)t,k});return it!=owned.end()&&it->second.gen==gen?it->second:LBo17{};}
void l17forget(LBo17 b,const void*t,uint32_t k){if(!b.id)return;std::lock_guard<std::mutex> g(serial);auto it=owned.find({(uintptr_t)t,k});if(it!=owned.end()&&it->second.id==b.id){uses018.erase(b.id);owned.erase(it);}}
void l17op(LBo17 b,unsigned kind,uint64_t a,uint64_t z,int rc){if(!b.id||b.gen!=l17active())return;emit(b.id,kind,a,z);if(rc)emit(b.id,18,kind,uint32_t(rc));}
void l17use(LBo17 b,uint64_t epoch,uint64_t fence){if(b.id&&b.gen==l17active()){if(mode018.load()){std::lock_guard<std::mutex> g(serial);if(generation.load()==b.gen)uses018[b.id].emplace(epoch,fence);}emit(b.id,14,epoch,fence);}}
void l17done(uint64_t epoch,uint64_t fence){if(unsigned gen=l17active()){if(mode018.load()){std::lock_guard<std::mutex> g(serial);if(generation.load()==gen)done018.emplace(epoch,fence);}emit(0,15,epoch,fence);}}

extern "C" __attribute__((visibility("hidden"))) int h020eligible(){
 static const bool use=[](){const char*n=getprogname();return n&&(!strcmp(n,"com.apple.WebKit.GPU")||!strcmp(n,"pool020probe"));}();return use;
}
extern "C" __attribute__((visibility("hidden"))) uint64_t h018state(){unsigned g=l17active();unsigned m=mode018.load();return g?(m&&g==generation.load()?((uint64_t(g)<<32)|m):0):(h020eligible()?((1ull<<63)|12):0);}
extern "C" __attribute__((visibility("hidden"))) int h018known(const void*t,uint32_t h){
 unsigned g=l17active();if(!g)return 0;std::lock_guard<std::mutex> lk(serial);auto b=owned.find({(uintptr_t)t,h});
 if(b==owned.end()||b->second.gen!=g)return 0;auto s=uses018.find(b->second.id);if(s==uses018.end()||s->second.empty())return 0;
 for(const auto& f:s->second)if(!done018.count(f))return 0;return 1;
}
extern "C" __attribute__((visibility("hidden"))) void h018mark(uint64_t id,unsigned stage,uint64_t a,uint64_t b){
 int e=errno;
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
 (void)syscall(179,0x31ca81fcull,id,0x48580000ull+stage,a,b);
#pragma clang diagnostic pop
 errno=e;
}
