// User-requested continuous Safari rate session. Main-thread control and explicit restoration.
#import <Foundation/Foundation.h>
#import <QuartzCore/QuartzCore.h>
#import <objc/runtime.h>
#include <mach/mach_time.h>
#include <dlfcn.h>
#include <stdio.h>
#include <unistd.h>
#include <sys/sysctl.h>
#include <stdatomic.h>
#include "force_config.h"
typedef struct {uint64_t time;double stamp,target,duration;float min,max,pref;uint32_t mode,kind;int64_t requested;} Row;
static Row rows[65536];static unsigned used;static BOOL forced,finished;
static CADisplayLink *chosen;static id handler;static CAFrameRateRange saved;
static void(*oldFired)(id,SEL,id);static void(*oldFPS)(id,SEL,NSInteger);static void(*oldRange)(id,SEL,CAFrameRateRange);
static Method firedMethod,fpsMethod,rangeMethod;static dispatch_source_t timer;static unsigned overflows;
static void record(unsigned kind,NSInteger fps,CAFrameRateRange range){
 if(kind==1)return;
 if(used==65536){overflows++;return;}Row*r=&rows[used++];r->time=mach_absolute_time();r->kind=kind;r->mode=forced;r->requested=fps;
 r->min=range.minimum;r->max=range.maximum;r->pref=range.preferred;
 if(kind==1){r->stamp=chosen.timestamp;r->target=chosen.targetTimestamp;r->duration=chosen.duration;}
}
static void writeStatus(const char*phase){
 char path[512],tmp[512];snprintf(path,sizeof path,"%s/status.json",FORCE_ROOT);snprintf(tmp,sizeof tmp,"%s/status.tmp",FORCE_ROOT);
 FILE*f=fopen(tmp,"w");if(!f)return;CAFrameRateRange r=chosen?chosen.preferredFrameRateRange:(CAFrameRateRange){0};
 fprintf(f,"{\"phase\":\"%s\",\"pid\":%d,\"forced\":%s,\"finished\":%s,\"rows\":%u,\"overflows\":%u,\"range\":[%.3f,%.3f,%.3f],\"handler\":\"%llx\",\"link\":\"%llx\"}\n",phase,getpid(),forced?"true":"false",finished?"true":"false",used,overflows,r.minimum,r.maximum,r.preferred,(uint64_t)(uintptr_t)(__bridge void*)handler,(uint64_t)(uintptr_t)(__bridge void*)chosen);
 fclose(f);rename(tmp,path);
}
static void fire(id self,SEL sel,id sender){
#if FORCE_DYNAMIC
 if(!chosen&&object_getClass(self)==objc_getClass("WKDisplayLinkHandler")&&[sender isKindOfClass:CADisplayLink.class]){
  handler=self;chosen=sender;saved=chosen.preferredFrameRateRange;record(0,0,saved);forced=YES;oldRange(chosen,@selector(setPreferredFrameRateRange:),CAFrameRateRangeMake(1,120,120));record(4,0,chosen.preferredFrameRateRange);writeStatus("preview120");
 }
#endif
 if(self==handler&&sender==chosen)record(1,0,chosen.preferredFrameRateRange);
 oldFired(self,sel,sender);
}
static void setFPS(id self,SEL sel,NSInteger fps){
 if(self==chosen){record(2,fps,(CAFrameRateRange){0});if(forced){oldRange(self,@selector(setPreferredFrameRateRange:),CAFrameRateRangeMake(1,120,120));return;}}
 oldFPS(self,sel,fps);
}
static void setRange(id self,SEL sel,CAFrameRateRange range){
 if(self==chosen){record(3,0,range);if(forced)range=CAFrameRateRangeMake(1,120,120);}
 oldRange(self,sel,range);
}
static void restore(const char*why){
 if(finished)return;
 forced=NO;if(chosen){oldRange(chosen,@selector(setPreferredFrameRateRange:),saved);record(5,0,chosen.preferredFrameRateRange);}
 BOOL owned=method_getImplementation(firedMethod)==(IMP)fire&&method_getImplementation(fpsMethod)==(IMP)setFPS&&method_getImplementation(rangeMethod)==(IMP)setRange;
 if(method_getImplementation(firedMethod)==(IMP)fire)method_setImplementation(firedMethod,(IMP)oldFired);
 if(method_getImplementation(fpsMethod)==(IMP)setFPS)method_setImplementation(fpsMethod,(IMP)oldFPS);
 if(method_getImplementation(rangeMethod)==(IMP)setRange)method_setImplementation(rangeMethod,(IMP)oldRange);
 BOOL restored=owned&&method_getImplementation(firedMethod)==(IMP)oldFired&&method_getImplementation(fpsMethod)==(IMP)oldFPS&&method_getImplementation(rangeMethod)==(IMP)oldRange;
 if(chosen){CAFrameRateRange r=chosen.preferredFrameRateRange;restored=restored&&r.minimum==saved.minimum&&r.maximum==saved.maximum&&r.preferred==saved.preferred;}
 finished=YES;dispatch_source_cancel(timer);timer=nil;
 char path[512];snprintf(path,sizeof path,"%s/callbacks.txt",FORCE_ROOT);FILE*f=fopen(path,"wx");
 if(f){mach_timebase_info_data_t tb;mach_timebase_info(&tb);fprintf(f,"RATE_TRACE pid=%d numer=%u denom=%u rows=%u dropped=%u restored=%d reason=%s\n",getpid(),tb.numer,tb.denom,used,overflows,restored,why);
  for(unsigned i=0;i<used;i++){Row*r=&rows[i];fprintf(f,"R %llu %u %u %lld %.3f %.3f %.3f %.9f %.9f %.9f\n",r->time,r->kind,r->mode,r->requested,r->min,r->max,r->pref,r->stamp,r->target,r->duration);}fclose(f);}
 writeStatus(restored?"restored":"restore_conflict");chosen=nil;handler=nil;
}
static void begin(void){
#if FORCE_DYNAMIC
 if(strcmp(getprogname(),"MobileSafari"))return;
 Class hc=objc_getClass("WKDisplayLinkHandler");if(!hc){writeStatus("no_handler_class");return;}
#else
 if(getpid()!=FORCE_PID||strcmp(getprogname(),"MobileSafari"))return;
 id h=(__bridge id)(void*)FORCE_HANDLER;
 if(object_getClass(h)!=objc_getClass("WKDisplayLinkHandler"))return;
 Ivar iv=class_getInstanceVariable(object_getClass(h),"_displayLink");id l=object_getIvar(h,iv);
 if((uintptr_t)(__bridge void*)l!=FORCE_LINK||object_getClass(l)!=CADisplayLink.class)return;
 handler=h;chosen=l;saved=chosen.preferredFrameRateRange;
 if(saved.minimum!=60||saved.maximum!=60||saved.preferred!=60){writeStatus("range_changed_before_install");chosen=nil;handler=nil;return;}
 Class hc=object_getClass(h);
#endif
 firedMethod=class_getInstanceMethod(hc,sel_registerName("displayLinkFired:"));
 fpsMethod=class_getInstanceMethod(CADisplayLink.class,@selector(setPreferredFramesPerSecond:));
 rangeMethod=class_getInstanceMethod(CADisplayLink.class,@selector(setPreferredFrameRateRange:));
 if(!firedMethod||!fpsMethod||!rangeMethod)return;
 oldFired=(void*)method_getImplementation(firedMethod);oldFPS=(void*)method_getImplementation(fpsMethod);oldRange=(void*)method_getImplementation(rangeMethod);
 method_setImplementation(firedMethod,(IMP)fire);method_setImplementation(fpsMethod,(IMP)setFPS);method_setImplementation(rangeMethod,(IMP)setRange);
 if(chosen)record(0,0,saved);writeStatus(chosen?"baseline":"waiting_link");
 timer=dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER,0,0,dispatch_get_main_queue());
 dispatch_source_set_timer(timer,dispatch_time(DISPATCH_TIME_NOW,1000000000),1000000000,10000000);
 dispatch_source_set_event_handler(timer,^{
  // Continuous operation was explicitly requested; mode 2 restores the original methods.
  char path[512];snprintf(path,sizeof path,"%s/mode",FORCE_ROOT);FILE*f=fopen(path,"r");int mode=-1;if(f){mode=fgetc(f);fclose(f);}
  if(mode=='2'){restore("requested_stop");return;}
  if(!chosen)return;
  if(mode=='1'&&!forced){forced=YES;record(4,0,saved);oldRange(chosen,@selector(setPreferredFrameRateRange:),CAFrameRateRangeMake(1,120,120));writeStatus("forced");}
  else if(mode=='0'&&forced){forced=NO;oldRange(chosen,@selector(setPreferredFrameRateRange:),saved);record(4,0,saved);writeStatus("baseline_restored");}
 });dispatch_resume(timer);
}
__attribute__((constructor)) static void load(void){
 char args[4096]={0};size_t n=sizeof(args)-1;
 if(sysctlbyname("kern.bootargs",args,&n,0,0)||!strstr(args,"nabu-test-package=hackios053"))return;
#if FORCE_DYNAMIC
 if(!strcmp(getprogname(),"MobileSafari")){
  void*original=dlopen("/redwood/lib/ex.dylib",RTLD_NOW|RTLD_GLOBAL);
  NSData*proof=[NSJSONSerialization dataWithJSONObject:@{@"pid":@(getpid()),@"original_library_loaded":@(original!=NULL)} options:0 error:NULL];
  [proof writeToFile:[@(FORCE_ROOT) stringByAppendingPathComponent:@"loaded.json"] atomically:YES];
  if(!original)return;
  dispatch_async(dispatch_get_main_queue(),^{begin();});
 }
#else
 if(getpid()==FORCE_PID)dispatch_async(dispatch_get_main_queue(),^{begin();});
#endif
}
