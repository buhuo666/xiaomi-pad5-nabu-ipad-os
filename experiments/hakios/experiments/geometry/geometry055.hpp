// Learning-key experiment only; defaults off. No object layout changes.
#pragma once
#include <atomic>
#include <cstdint>
namespace geometry055 {
inline std::atomic<uint64_t> state{0}; // generation << 1 | enabled
inline std::atomic<uint64_t> counters[5]{}; // off, attempted, classified, unknown, lastClass
inline void count(unsigned n){counters[n].fetch_add(1,std::memory_order_relaxed);}
inline unsigned mode(){return unsigned(state.load(std::memory_order_acquire)&1);}
inline int control(unsigned value){
 if(value>1)return 1;
 uint64_t before=state.load(std::memory_order_acquire);
 while((before&1)!=value){
  const uint64_t after=((before&~uint64_t(1))+2)|value;
  if(state.compare_exchange_weak(before,after,std::memory_order_acq_rel,std::memory_order_acquire))break;
 }
 return 0;
}
inline int metrics(uint64_t*out,unsigned n){
 if(!out||n<7)return 1;
 out[0]=1;out[1]=state.load(std::memory_order_acquire);
 for(unsigned i=0;i<5;i++)out[i+2]=counters[i].load(std::memory_order_relaxed);
 return 0;
}
}
