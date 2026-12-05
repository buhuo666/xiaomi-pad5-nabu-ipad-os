/* Extra slots are nodes, not preallocated textures. Protected by hm_memoryless_lock.
 * A node removed under the lock releases Metal resources and its device after unlock. */
#include <dispatch/dispatch.h>
#define HM019_MAX_EXTRA 4
#define HM019_TTL_US 750000ull
struct hm019node {struct hm_memoryless k;id device;uint64_t expires;struct hm019node*next;};
static struct hm019node *hm019extra;
static unsigned hm019n;static uint64_t hm019nom,hm019phys,hm019generation;
static uint64_t hm019growth,hm019hits,hm019rejected,hm019idle,hm019pressure,hm019max,hm019peak;
static BOOL hm019blocked,hm019armed;static dispatch_source_t hm019source;
#include "tier020.inc"
static void hm020shrink(uint64_t,struct hm019node**);
static BOOL hm019on(uint64_t st){return (unsigned)st==6||(unsigned)st==8||hm020on(st);}
static void hm019unlink(struct hm019node**p,struct hm019node**dead){
 struct hm019node*n=*p;*p=n->next;hm019n--;hm019nom-=n->k.bytes;hm019phys-=n->k.phys;n->next=*dead;*dead=n;
}
static void hm019dispose(struct hm019node*n){while(n){struct hm019node*next=n->next;
 if(n->k.texture)hakios_metal_texture_free(n->k.texture);[n->device release];free(n);n=next;}}
static void hm019expire(uint64_t now,BOOL all,struct hm019node**dead){
 for(struct hm019node**p=&hm019extra;*p;){if(all||(*p)->expires<=now){hm019unlink(p,dead);if(!all)hm019idle++;}else p=&(*p)->next;}
}
static void hm019applyPressure(unsigned long flags){
 struct hm019node*dead=NULL;pthread_mutex_lock(&hm_memoryless_lock);
 if(flags&(DISPATCH_MEMORYPRESSURE_WARN|DISPATCH_MEMORYPRESSURE_CRITICAL)){hm019blocked=YES;hm020reset();hm019pressure+=hm019n;hm019expire(0,YES,&dead);}
 else if(flags&DISPATCH_MEMORYPRESSURE_NORMAL)hm019blocked=NO;
 pthread_mutex_unlock(&hm_memoryless_lock);hm019dispose(dead);
}
static void hm019watch(void){
 static dispatch_once_t once;dispatch_once(&once,^{
  hm019source=dispatch_source_create(DISPATCH_SOURCE_TYPE_MEMORYPRESSURE,0,DISPATCH_MEMORYPRESSURE_NORMAL|DISPATCH_MEMORYPRESSURE_WARN|DISPATCH_MEMORYPRESSURE_CRITICAL,dispatch_get_global_queue(DISPATCH_QUEUE_PRIORITY_DEFAULT,0));
  if(hm019source){dispatch_source_set_event_handler(hm019source,^{@autoreleasepool{hm019applyPressure(dispatch_source_get_data(hm019source));}});dispatch_resume(hm019source);}
 });
}
static void hm019schedule(void);
static void hm019timer(void*unused){(void)unused;@autoreleasepool{
 struct hm019node*dead=NULL;pthread_mutex_lock(&hm_memoryless_lock);hm019armed=NO;
 uint64_t actual=h018state();if(actual!=hm019generation)hm020reset();hm019expire(l17us(),!hm019on(actual),&dead);hm020shrink(l17us(),&dead);hm019schedule();
 pthread_mutex_unlock(&hm_memoryless_lock);hm019dispose(dead);}}
static void hm019schedule(void){uint64_t next=hm020deadline();if(hm019armed||(!hm019extra&&next==UINT64_MAX))return;uint64_t now=l17us();
 for(struct hm019node*n=hm019extra;n;n=n->next)if(n->expires<next)next=n->expires;
 hm019armed=YES;dispatch_after_f(dispatch_time(DISPATCH_TIME_NOW,(int64_t)((next>now?next-now:1)*1000)),
 dispatch_get_global_queue(DISPATCH_QUEUE_PRIORITY_DEFAULT,0),NULL,hm019timer);
}
static void hm019sync(uint64_t st,struct hm019node**dead){
 if(st!=hm019generation){hm020reset();hm019expire(0,YES,dead);hm019generation=st;}
 if(hm019on(st)&&hm019extra)hm019expire(l17us(),NO,dead);if(hm020on(st))hm020shrink(l17us(),dead);
}
static struct hm019node**hm019old(void){struct hm019node**v=&hm019extra;
 for(struct hm019node**p=&hm019extra;*p;p=&(*p)->next)if((*p)->k.given<(*v)->k.given)v=p;return v;}
static void hm019fit(uint64_t nom,uint64_t phys,struct hm019node**dead){
 while(hm019extra&&(hm019nom+nom>hm020budget()||hm019phys+phys>hm020budget())){struct hm019node**old=hm019old();hm020remember((*old)->k,2,(*old)->device);hm019unlink(old,dead);}
}
static void hm020shrink(uint64_t now,struct hm019node**dead){
  BOOL changed=NO;for(unsigned i=0;i<2;i++)if(hm020tier[i]&&now>=hm020needed[i]+HM020_DECAY){hm020tier[i]=0;hm020credit[i]=0;changed=YES;}
  if(changed){memset(hm020g,0,sizeof(hm020g));while(hm019n>hm020slots())hm019unlink(hm019old(),dead);
   while(hm019extra&&(hm019nom+hm_memoryless_bytes>hm020budget()||hm019phys+hm018phys>hm020budget()))hm019unlink(hm019old(),dead);}
 }
static void hm019spill(struct hm_memoryless k,struct hm_memoryless in,id device,struct hm019node**dead){
 if(!hm019source||hm019blocked||k.owner!=in.owner||hm_memoryless_bytes+in.bytes>hm020budget()||hm018phys+in.phys>hm020budget())return;
 /* Allocate metadata only on real slot pressure. Allocation failure keeps baseline eviction. */
 struct hm019node*n=calloc(1,sizeof(*n));if(!n)return;
 if(hm019n>=hm020slots()){struct hm019node**old=hm019old();hm020remember((*old)->k,1,(*old)->device);hm019unlink(old,dead);}
 hm019fit(hm_memoryless_bytes+in.bytes,hm018phys+in.phys,dead);
 n->k=k;n->device=[device retain];n->expires=l17us()+HM019_TTL_US;n->next=hm019extra;hm019extra=n;
 hm019nom+=k.bytes;hm019phys+=k.phys;hm019n++;hm019growth++;
 if(hm019n>hm019max)hm019max=hm019n;hm019schedule();
}
static hakios_metal_texture*hm019take(struct hm_memoryless req,hakios_metal_device*d,struct hm019node**dead){
 for(struct hm019node**p=&hm019extra;*p;p=&(*p)->next){struct hm019node*n=*p;struct hm_memoryless k=n->k;
  if(k.owner!=req.owner||k.type!=req.type||k.format!=req.format||k.width!=req.width||k.height!=req.height||k.levels!=req.levels||k.usage!=req.usage)continue;
  if(!h018ready(k.texture,d)){hm019rejected++;continue;}
  hm020use(l17us());hm019unlink(p,dead);n->k.texture=NULL;hm019hits++;return k.texture;
 }return NULL;
}
/* Only the separately staged fixture may request a synthetic pressure notification. */
__attribute__((visibility("default"))) int hackios019_fixture_metrics(uint64_t*out,unsigned n,unsigned pressure){
 if(!out||n!=10||!getprogname()||strcmp(getprogname(),"pool019probe"))return -1;
 if(pressure==1)hm019applyPressure(DISPATCH_MEMORYPRESSURE_WARN);else if(pressure==2)hm019applyPressure(DISPATCH_MEMORYPRESSURE_NORMAL);else if(pressure)return -1;
 pthread_mutex_lock(&hm_memoryless_lock);uint64_t a[]={hm019n,hm019phys,hm019growth,hm019hits,hm019rejected,hm019idle,hm019pressure,hm019max,hm019peak,hm019blocked};
 memcpy(out,a,sizeof(a));pthread_mutex_unlock(&hm_memoryless_lock);return 0;
}

__attribute__((visibility("default"))) int hackios020_fixture_metrics(uint64_t*out,unsigned n,unsigned pressure){
 if(!out||n!=20||!getprogname()||strcmp(getprogname(),"pool020probe"))return -1;
 if(pressure==1)hm019applyPressure(DISPATCH_MEMORYPRESSURE_WARN);else if(pressure==2)hm019applyPressure(DISPATCH_MEMORYPRESSURE_NORMAL);else if(pressure)return -1;
 pthread_mutex_lock(&hm_memoryless_lock);uint64_t a[]={hm019n,hm019phys,hm019growth,hm019hits,hm019rejected,hm019idle,hm019pressure,hm019max,hm019peak,hm019blocked,8+hm020slots(),hm020budget(),hm020raises[0],hm020raises[1],hm020denied,hm020ram,hm018phys+hm019phys,hm020credit[0],hm020credit[1],hm020ticket};
 memcpy(out,a,sizeof(a));pthread_mutex_unlock(&hm_memoryless_lock);return 0;
}
