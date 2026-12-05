// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdint.h>

namespace NabuFastRpc {
// The archive remains immutable; registry calls have an explicitly bound
// filesystem owner. Every callback returns its actual filesystem error.
struct RegistryOps {
    void *cookie=nullptr;
    bool (*owns)(const char *)=nullptr;
    int (*open)(void *,const char *,const char *,void *&,uint32_t &)=nullptr;
    int (*read)(void *,void *,uint32_t,uint8_t *,uint32_t,uint32_t &)=nullptr;
    int (*write)(void *,void *,uint32_t,const uint8_t *,uint32_t,uint32_t &)=nullptr;
    int (*size)(void *,void *,uint32_t &)=nullptr;
    int (*flush)(void *,void *)=nullptr;
    int (*close)(void *,void *)=nullptr;
    int (*stat)(void *,const char *,bool &,uint32_t &,int64_t &,int64_t &)=nullptr;
    int (*list)(void *,const char *,unsigned,char *,unsigned,uint32_t &)=nullptr;
    int (*mkdir)(void *,const char *,uint32_t)=nullptr;
    int (*rename)(void *,const char *,const char *)=nullptr;
    int (*remove)(void *,const char *)=nullptr;
    int (*truncate)(void *,void *,uint32_t)=nullptr;
    template<class Store> static RegistryOps bind(Store &store){
        return {&store,Store::owns,
            [](void *s,const char *p,const char *m,void *&h,uint32_t &n){return static_cast<Store *>(s)->open(p,m,h,n);},
            [](void *s,void *h,uint32_t o,uint8_t *b,uint32_t n,uint32_t &a){return static_cast<Store *>(s)->read(h,o,b,n,a);},
            [](void *s,void *h,uint32_t o,const uint8_t *b,uint32_t n,uint32_t &a){return static_cast<Store *>(s)->write(h,o,b,n,a);},
            [](void *s,void *h,uint32_t &n){return static_cast<Store *>(s)->size(h,n);},
            [](void *s,void *h){return static_cast<Store *>(s)->flush(h);},
            [](void *s,void *h){return static_cast<Store *>(s)->close(h);},
            [](void *s,const char *p,bool &d,uint32_t &n,int64_t &t,int64_t &ns){return static_cast<Store *>(s)->stat(p,d,n,t,ns);},
            [](void *s,const char *p,unsigned i,char *b,unsigned c,uint32_t &n){return static_cast<Store *>(s)->list(p,i,b,c,n);},
            [](void *s,const char *p,uint32_t m){return static_cast<Store *>(s)->mkdir(p,m);},
            [](void *s,const char *a,const char *b){return static_cast<Store *>(s)->rename(a,b);},
            [](void *s,const char *p){return static_cast<Store *>(s)->remove(p);},
            [](void *s,void *h,uint32_t n){return static_cast<Store *>(s)->truncate(h,n);}};
    }
};
}
