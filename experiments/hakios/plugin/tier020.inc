/* Repeated reuse of an evicted descriptor, not a burst of unrelated allocations, earns a tier.
 * This include lives in the elastic pool. All counters protected by its existing mutex.
 * The only live RAM query is outside that mutex, before committing a requested increase. */
#include <mach/mach.h>
#include <mach/mach_host.h>
#define HM020_WINDOW 500000ull
#define HM020_DECAY 1500000ull
#define HM020_HEADROOM (384ull<<20)
struct hm020ghost {struct hm_memoryless k;uint64_t at;unsigned reason;};
static struct hm020ghost hm020g[32];
static unsigned hm020cursor,hm020tier[2],hm020credit[2],hm020pending;
static uint64_t hm020first[2],hm020needed[2],hm020nextProbe,hm020ticket,hm020raises[2],hm020denied,hm020ram;
static BOOL hm020on(uint64_t st){return (unsigned)st==10||(unsigned)st==12;}
static unsigned hm020slots(void){return 4+4*hm020tier[0];}
static uint64_t hm020budget(void){return (48ull+16*hm020tier[1])<<20;}
static void hm020reset(void){
 memset(hm020g,0,sizeof(hm020g));memset(hm020tier,0,sizeof(hm020tier));memset(hm020credit,0,sizeof(hm020credit));
 memset(hm020first,0,sizeof(hm020first));memset(hm020needed,0,sizeof(hm020needed));hm020pending=0;hm020nextProbe=0;hm020ticket++;
}
static void hm020remember(struct hm_memoryless k,unsigned cause,id device){
 if(!cause||!hm020on(hm019generation)||hm019blocked||k.owner!=[device hmPoolOwner018]||!h018ready(k.texture,[device hakiosDevice]))return;
 struct hm020ghost*g=&hm020g[hm020cursor++%32];k.texture=NULL;g->k=k;g->at=l17us();g->reason=cause;
}
static unsigned hm020match(struct hm_memoryless k,uint64_t now){
 if(hm019blocked||!hm020on(hm019generation))return 0;
 struct hm020ghost*match=NULL;
 for(unsigned i=0;i<32;i++){struct hm020ghost*g=&hm020g[i];struct hm_memoryless v=g->k;
  if(!g->reason||now-g->at>HM020_WINDOW||k.owner!=v.owner||k.type!=v.type||k.format!=v.format||k.width!=v.width||k.height!=v.height||k.usage!=v.usage||k.levels!=v.levels)continue;
  if(!match||g->at>match->at)match=g;
 }
 if(!match)return 0;unsigned causes=match->reason;match->reason=0;
 for(unsigned i=0;i<2;i++)if(causes&(1u<<i)){
  if(now-hm020first[i]>HM020_WINDOW){hm020first[i]=now;hm020credit[i]=0;}
  if(hm020credit[i]<3)hm020credit[i]++;
  if(hm020tier[i])hm020needed[i]=now;
 }
 if(hm020pending||now<hm020nextProbe)return 0;
 unsigned mask=0;for(unsigned i=0;i<2;i++)if(hm020credit[i]>=3&&hm020tier[i]<2&&now-hm020first[i]<=HM020_WINDOW)mask|=1u<<i;
 if(mask){hm020pending=mask;hm020nextProbe=now+250000;}return mask;
}
static uint64_t hm020freeRAM(void){
 vm_statistics64_data_t v={0};mach_msg_type_number_t n=HOST_VM_INFO64_COUNT;
 mach_port_t host=mach_host_self();vm_size_t page=0;uint64_t amount=0;
 if(host_page_size(host,&page)==KERN_SUCCESS&&host_statistics64(host,HOST_VM_INFO64,(host_info64_t)&v,&n)==KERN_SUCCESS&&n>=HOST_VM_INFO64_COUNT&&page)
  amount=(uint64_t)v.free_count*page;
 mach_port_deallocate(mach_task_self(),host);return amount;
}
static void hm019schedule(void);
static void hm020commit(unsigned mask,uint64_t ticket,uint64_t st){
 if(!mask)return;uint64_t free=hm020freeRAM(),now=l17us();pthread_mutex_lock(&hm_memoryless_lock);
 if(hm020pending==mask&&hm020ticket==ticket&&hm019generation==st&&h018state()==st&&!hm019blocked){
  hm020pending=0;hm020ram=free;
  for(unsigned i=0;i<2;i++)if(mask&(1u<<i)){
   hm020credit[i]=0;if(now-hm020first[i]>HM020_WINDOW)continue;
   if(free>=HM020_HEADROOM&&hm020tier[i]<2){hm020tier[i]++;hm020needed[i]=now;hm020raises[i]++;}else hm020denied++;
  }hm019schedule();
 }pthread_mutex_unlock(&hm_memoryless_lock);
}
static uint64_t hm020deadline(void){uint64_t next=UINT64_MAX;
 for(unsigned i=0;i<2;i++)if(hm020tier[i]&&hm020needed[i]+HM020_DECAY<next)next=hm020needed[i]+HM020_DECAY;return next;}
static void hm020use(uint64_t now){
 if(hm020tier[0]&&hm019n>4)hm020needed[0]=now;
 if(hm020tier[1]&&(hm019nom+hm_memoryless_bytes>HM_MEMORYLESS_KEEP||hm019phys+hm018phys>HM_MEMORYLESS_KEEP))hm020needed[1]=now;
}
