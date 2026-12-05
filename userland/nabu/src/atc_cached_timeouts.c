/* 20F66 cache stubs branch directly to mach_msg and bypass dyld interposing.
 * In atc only, give the four observed cached HWInfo RPCs real transport
 * deadlines by changing their options/timeout MOV instructions on private
 * COW pages. No replies, payloads, signing results or on-disk system code change.
 */
#include <stdint.h>
#include <stddef.h>
#include <stdarg.h>
extern const char *getprogname(void);
extern char *getenv(const char *);
extern int *__error(void);
extern int getpagesize(void);
extern uint32_t mach_task_self_;
extern uint32_t _dyld_image_count(void);
extern const char *_dyld_get_image_name(uint32_t);
extern intptr_t _dyld_get_image_vmaddr_slide(uint32_t);
extern int32_t vm_region_64(uint32_t,uint64_t *,uint64_t *,int32_t,int32_t *,uint32_t *,uint32_t *);
extern int32_t vm_region_recurse_64(uint32_t,uint64_t *,uint64_t *,uint32_t *,int32_t *,uint32_t *);
extern int32_t vm_protect(uint32_t,uint64_t,uint64_t,int32_t,int32_t);
extern int32_t mach_port_deallocate(uint32_t,uint32_t);
extern void sys_icache_invalidate(void *,size_t);
extern void syslog(int,const char *,...);
extern int vsnprintf(char *,size_t,const char *,va_list);
extern int open(const char *,int,...),close(int),getpid(void);
extern long write(int,const void *,size_t);

static int report_fd=-1;
static void report(const char *format,...)
{
    char line[512];va_list args;va_start(args,format);
    int length=vsnprintf(line,sizeof(line),format,args);va_end(args);
    if(length<0)return;
    if((size_t)length>=sizeof(line))length=sizeof(line)-1;
    syslog(5,"NABU ATC CACHE TIMEOUT: %s",line);
    if(report_fd>=0){write(report_fd,line,(size_t)length);write(report_fd,"\n",1);}
}

struct cache_rpc_image {const char *path;uintptr_t instructions[4];};
static const struct cache_rpc_image cached_images[]={
    {"/System/Library/PrivateFrameworks/AirTrafficDevice.framework/AirTrafficDevice",
     {0x1c5013b70ULL,0x1c5013b7cULL,0x1c50135dcULL,0x1c50135e8ULL}},
    {"/System/Library/PrivateFrameworks/iTunesCloud.framework/iTunesCloud",
     {0x19fefb914ULL,0x19fefb920ULL,0x19fefb380ULL,0x19fefb38cULL}},
};
static int same(const char *a,const char *b)
{if(!a||!b)return 0;while(*a&&*a==*b){++a;++b;}return *a==*b;}

static int install_cache_image(const struct cache_rpc_image *image,intptr_t slide)
{
    const uint32_t original[]={0x52800061,0x52800005,0x52800061,0x52800005};
    /* mov w1,#0x113 and mov w5,#5000; only options and timeout change. */
    const uint32_t replacement[]={0x52802261,0x52827105,0x52802261,0x52827105};
    uintptr_t addresses[4];uint64_t page_size=(uint64_t)getpagesize();
    for(unsigned i=0;i<4;++i){
        addresses[i]=image->instructions[i]+slide;
        if(*(const volatile uint32_t *)addresses[i]!=original[i])return -2;
    }
    uint64_t page=addresses[0]&~(page_size-1);
    for(unsigned i=1;i<4;++i)if((addresses[i]&~(page_size-1))!=page)return -3;
    uint64_t start=page,length=0;int32_t info[9]={0};uint32_t count=9,object=0;
    int32_t result=vm_region_64(mach_task_self_,&start,&length,9,info,&count,&object);
    if(object)mach_port_deallocate(mach_task_self_,object);
    report("basic page=0x%llx kr=%d start=0x%llx size=0x%llx count=%u protection=%d submap=%d",
        (unsigned long long)page,result,(unsigned long long)start,(unsigned long long)length,count,info[0],info[4]);
    /* BASIC_INFO describes the outer shared-region submap, not necessarily
     * the executable leaf. XNU vm_region.h's packed short-info is 12 words;
     * is_submap is word 8. Descend at the same target page until its leaf. */
    uint32_t depth=0;int32_t leaf[12];
    do {
        start=page;length=0;count=12;
        for(unsigned i=0;i<12;++i)leaf[i]=0;
        result=vm_region_recurse_64(mach_task_self_,&start,&length,&depth,leaf,&count);
        report("leaf page=0x%llx kr=%d start=0x%llx size=0x%llx count=%u depth=%u protection=%d submap=%d",
            (unsigned long long)page,result,(unsigned long long)start,(unsigned long long)length,count,depth,leaf[0],leaf[8]);
        if(result||count!=12||start>page||page+page_size>start+length)return -3;
        if(leaf[8])++depth;
    }while(leaf[8]);
    if(!(leaf[0]&4))return -3;
    result=vm_protect(mach_task_self_,page,page_size,0,leaf[0]|2|16);
    report("make_private page=0x%llx kr=%d protection=%d",(unsigned long long)page,result,leaf[0]|2|16);
    if(result)return -4;
    /* Install timeout first, then enable its options. All stores are aligned. */
    for(unsigned i=1;i<4;i+=2)__atomic_store_n((uint32_t *)addresses[i],replacement[i],__ATOMIC_RELEASE);
    for(unsigned i=0;i<4;i+=2)__atomic_store_n((uint32_t *)addresses[i],replacement[i],__ATOMIC_RELEASE);
    sys_icache_invalidate((void *)(uintptr_t)page,(size_t)page_size);
    result=vm_protect(mach_task_self_,page,page_size,0,leaf[0]);
    report("restore page=0x%llx kr=%d protection=%d",(unsigned long long)page,result,leaf[0]);
    if(result)return -5;
    for(unsigned i=0;i<4;++i)if(*(const volatile uint32_t *)addresses[i]!=replacement[i])return -6;
    return 1;
}

__attribute__((constructor)) static void install_cached_deadlines(void)
{
    int saved=*__error();
    if(same(getprogname(),"atc")&&same(getenv("NABU_ATC_CACHE_TIMEOUT"),"1")){
        /* iOS fcntl.h: O_WRONLY|O_CREAT|O_TRUNC. AFC can read this result
         * even when the host starts collecting syslog after the constructor. */
        report_fd=open("/private/var/mobile/Media/nabu-atc-timeouts.txt",0x601,0644);
        report("begin pid=%d version=i4-08",getpid());
        unsigned found=0;
        for(unsigned j=0;j<sizeof(cached_images)/sizeof(cached_images[0]);++j){
            for(uint32_t i=0;i<_dyld_image_count();++i){
                if(!same(_dyld_get_image_name(i),cached_images[j].path))continue;
                int result=install_cache_image(&cached_images[j],_dyld_get_image_vmaddr_slide(i));
                report("image=%s result=%d options=0x113 timeout_ms=5000 private_COW_only=1",cached_images[j].path,result);
                ++found;break;
            }
        }
        report("located_images=%u expected=2 complete=1",found);
        if(report_fd>=0)close(report_fd);
        report_fd=-1;
    }
    *__error()=saved;
}
