#include "quad_class053.hpp"
#include "adaptive024.hpp"
#include <array>
#include <cassert>
#include <cstdio>
#include <limits>
struct Vertex {float p[4];uint32_t padding[8];};
static std::array<Vertex,4> verts(float w,float h=2560,float dx=0,float dy=0){std::array<Vertex,4>v{};v[0]={{dx,dy,0,1},{}};v[1]={{dx+w,dy,0,1},{}};v[2]={{dx+w,dy+h,0,1},{}};v[3]={{dx,dy+h,0,1},{}};return v;}
int main(){
 uint16_t ix[6]={0,1,2,2,3,0};auto light=verts(736),heavy=verts(1600);unsigned checks=0;
 auto key=[&](const auto&v){return quad053::classify({v.data(),sizeof v},0,sizeof(Vertex),{ix,sizeof ix},0,0,0,1600,2560);};
 auto lk=key(light),hk=key(heavy);assert(lk&&hk&&lk!=hk);checks++;
 for(unsigned i=0;i<128;i++){auto v=verts(736,2560,float(i),-float(i));for(auto&x:v)for(auto&z:x.padding)z=i*7919;assert(key(v)==lk);checks++;}
 auto bad=heavy;bad[2].p[0]=1599;assert(!key(bad));checks++;bad=heavy;bad[0].p[0]=std::numeric_limits<float>::quiet_NaN();assert(!key(bad));checks++;
 bad=heavy;bad[3].p[3]=2;assert(!key(bad));checks++;bad=verts(0);assert(!key(bad));checks++;
 for(uint64_t bytes=0;bytes<3*sizeof(Vertex)+16;bytes++){assert(!quad053::classify({heavy.data(),bytes},0,sizeof(Vertex),{ix,sizeof ix},0,0,0,1600,2560));checks++;}
 for(uint64_t bytes=0;bytes<sizeof ix;bytes++){assert(!quad053::classify({heavy.data(),sizeof heavy},0,sizeof(Vertex),{ix,bytes},0,0,0,1600,2560));checks++;}
 assert(!quad053::classify({heavy.data(),sizeof heavy},UINT64_MAX,48,{ix,sizeof ix},0,0,0,1600,2560));checks++;
 // Same first-pass shader/viewport signature, light frames with a periodic heavy frame.
 // Original bank shares both costs; geometry classes retain two independent histories.
 adaptive024::Registry old,next;unsigned oldHeavy=0,newHeavy=0,newLight=0;uint64_t now=1;
 for(unsigned i=0;i<1280;i++){
  bool h=i%20==19;auto a=old.begin(1,i+1,1,now++),b=next.begin(1,i+1,h?hk:lk,now++);
  old.seal(a.token,123,a.gmem,true,now++);next.seal(b.token,123,b.gmem,true,now++);
  double s=h?7380:1420,g=h?6420:2305;
  assert(old.complete(1,a.token,a.gmem,a.gmem?g:s,now++));assert(next.complete(1,b.token,b.gmem,b.gmem?g:s,now++));
  if(i>=200){if(h){oldHeavy+=a.gmem;newHeavy+=b.gmem;}else newLight+=b.gmem;}
 }
 assert(newHeavy>oldHeavy&&newLight==0);old.forgetQueue(1);next.forgetQueue(1);assert(!next.info().pending&&!next.info().queues);
 printf("PASS checks=%u mixed_jobs=1280 old_heavy_gmem=%u new_heavy_gmem=%u new_light_gmem=%u synthetic_costs_not_device_performance=1\n",checks,oldHeavy,newHeavy,newLight);
}
