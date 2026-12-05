// SPDX-License-Identifier: MIT
#include "geometry055.hpp"
#include <cassert>
#include <thread>
#include <vector>
#include <cstdio>
int main(){
 uint64_t original[7]={};assert(!geometry055::metrics(original,7)&&original[1]==0);
 assert(geometry055::control(2)==1&&geometry055::metrics(nullptr,7)==1&&geometry055::metrics(original,6)==1);
 for(unsigned mode:{0u,1u,1u,0u,1u,0u}){
  uint64_t before[7],after[7];assert(!geometry055::metrics(before,7));assert(!geometry055::control(mode));assert(!geometry055::metrics(after,7));
  assert((after[1]&1)==mode&&after[1]/2==before[1]/2+((before[1]&1)!=mode));
 }
 std::vector<std::thread> workers;
 for(unsigned t=0;t<4;t++)workers.emplace_back([t]{uint64_t previous=0;for(unsigned i=0;i<1000;i++){
  assert(!geometry055::control((i+t)%2));uint64_t a[7];assert(!geometry055::metrics(a,7));assert(a[0]==1&&a[1]>=previous);previous=a[1];}});
 for(auto&t:workers)t.join();assert(!geometry055::control(0));
 puts("PASS default-off, invalid inputs, idempotence, generation and4000 concurrent state updates");
}
