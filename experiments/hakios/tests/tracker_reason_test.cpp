#include <cassert>
#include <cstdio>
#include <thread>
#include <vector>
#include "../src/daily_tracker.cpp"
int main(){
 const void*t=reinterpret_cast<void*>(0x123400);unsigned h=7;uint64_t rid=100;
 assert(h053trackerReason(t,h,rid)==8);h020enroll(t,h,rid);assert(h053trackerReason(t,h,rid)==32);
 h020submitted(t,1,2,&h,1,sizeof h,1);assert(h053trackerReason(t,h,rid)==64);assert(!h020ready020(t,h,rid));
 h020submitted(t,1,3,&h,1,sizeof h,1);h020completed(t,1,2);assert(h053trackerReason(t,h,rid)==64);assert(!h020ready020(t,h,rid));
 h020completed(t,1,3);assert(h053trackerReason(t,h,rid)==0&&h020ready020(t,h,rid));
 assert(h053trackerReason(t,h,rid+1)&8);h020drop(t,h);assert(h053trackerReason(t,h,rid)==8);
 h020enroll(t,h,rid);h020submitted(t,1,4,&h,1,sizeof h,0);assert(h053trackerReason(t,h,rid)&16);assert(!h020ready020(t,h,rid));h020drop(t,h);
 for(unsigned k=0;k<1000;k++){h020enroll(t,h,rid+k);h020submitted(t,2,10000+k,&h,1,sizeof h,1);std::thread x([&]{h020completed(t,2,10000+k);});while(!h020ready020(t,h,rid+k)){unsigned r=h053trackerReason(t,h,rid+k);assert(r==64||r==0);}x.join();h020drop(t,h);}
 for(unsigned j=1;j<1024;j++)h020enroll(t,j,j+10000);
 unsigned excluded=0;for(unsigned j=1;j<1024;j++){unsigned r=h053trackerReason(t,j,j+10000);assert(r==8||r==32);excluded+=r==8;h020drop(t,j);}assert(excluded);
 puts("PASS original tracker readiness, all-use fence, unknown/missing/unused, concurrent completion1000, collision exclusion");
}
