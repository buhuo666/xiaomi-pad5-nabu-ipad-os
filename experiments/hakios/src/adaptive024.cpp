#include "adaptive024.hpp"
#include <chrono>
#include <cstdlib>
#include <cstring>
#include <mutex>
namespace adaptive024 {
namespace {std::mutex lock;Registry registry;}
#ifndef H024_DEFAULT_MODE
#define H024_DEFAULT_MODE 0
#endif
int mode(){static int value=[](){const char*p=std::getenv("HACKIOS_ADAPTIVE024");return p&&p[0]>='0'&&p[0]<='3'&&!p[1]?p[0]-'0':H024_DEFAULT_MODE;}();return value;}
uint64_t nowNs(){return uint64_t(std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now().time_since_epoch()).count());}
Choice begin(const void*q,const void*c,uint64_t key){std::lock_guard<std::mutex> g(lock);return registry.begin(uintptr_t(q),uintptr_t(c),key,nowNs());}
void seal(uint64_t t,uint64_t s,bool g,bool e){std::lock_guard<std::mutex> guard(lock);registry.seal(t,s,g,e,nowNs());}
void complete(const void*q,uint64_t t,bool g,double us){std::lock_guard<std::mutex> guard(lock);registry.complete(uintptr_t(q),t,g,us,nowNs());}
void forgetQueue(const void*q){std::lock_guard<std::mutex> g(lock);registry.forgetQueue(uintptr_t(q));}
void forgetCommand(const void*c){std::lock_guard<std::mutex> g(lock);registry.forgetCommand(uintptr_t(c));}
Info info(){std::lock_guard<std::mutex> g(lock);return registry.info();}
}
