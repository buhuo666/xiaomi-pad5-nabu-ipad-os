#pragma once
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
#define L17 __attribute__((visibility("hidden")))
typedef struct {uint64_t id,prev;unsigned gen,priorGen,ok;} LDesc17;
typedef struct {uint64_t id;unsigned gen;} LBo17;
L17 void l17publish(uint64_t startNs,uint64_t endNs,unsigned gen);
L17 unsigned l17active(void);
L17 uint64_t l17us(void);
L17 LDesc17 l17desc(unsigned gen,uint32_t w,uint32_t h,uint32_t fmt,uint32_t type,uint32_t depth,uint32_t arr,uint32_t levels,uint32_t samples,uint32_t usage,uint32_t storage,uint32_t options);
L17 void l17core(uint32_t fmt,uint32_t type,uint32_t usage,uint32_t compressed);
L17 void l17end(LDesc17*);
L17 LBo17 l17spawn(uint64_t bytes,uint32_t flags);
L17 void l17bind(LBo17,const void*,uint32_t);
L17 LBo17 l17get(const void*,uint32_t);
L17 void l17forget(LBo17,const void*,uint32_t);
L17 void l17op(LBo17,unsigned kind,uint64_t start,uint64_t end,int rc);
L17 void l17use(LBo17,uint64_t epoch,uint64_t fence);
L17 void l17done(uint64_t epoch,uint64_t fence);
#ifdef __cplusplus
}
template<class Fn> static inline int l17timed(LBo17 b,unsigned kind,Fn fn){
    if(!b.id)return fn();
    const uint64_t a=l17us();int r=fn();const uint64_t z=l17us();l17op(b,kind,a,z,r);return r;
}
#endif
