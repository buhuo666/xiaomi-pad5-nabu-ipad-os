#include <assert.h>
#include <stdio.h>
#include <string.h>
#define open test_open
#define write test_write
#define close test_close
#define getpid test_getpid
#include "../src/atc_cached_timeouts.c"
#undef open
#undef write
#undef close
#undef getpid
static _Alignas(16384) uint32_t memory[8192];
static const char *program="",*option="1";
static int error_value,protect_failure,restore_failure,protect_calls,flush_calls;
static int region_failure,leaf_protection,nested,region_calls,file_open;
static char diagnostic[4096];static size_t diagnostic_length;
int test_open(const char *path,int flags,...){assert(!strcmp(path,"/private/var/mobile/Media/nabu-atc-timeouts.txt")&&flags==0x601);file_open=1;return 123;}
int test_close(int fd){assert(fd==123&&file_open);file_open=0;return 0;}
int test_getpid(void){return 145;}
long test_write(int fd,const void *p,size_t n){assert(fd==123&&file_open&&diagnostic_length+n<sizeof(diagnostic));memcpy(diagnostic+diagnostic_length,p,n);diagnostic_length+=n;diagnostic[diagnostic_length]=0;return (long)n;}
uint32_t mach_task_self_=1;
const char *getprogname(void){return program;}
char *getenv(const char *name){assert(!strcmp(name,"NABU_ATC_CACHE_TIMEOUT"));return (char *)option;}
int *__error(void){return &error_value;}
int getpagesize(void){return 16384;}
uint32_t _dyld_image_count(void){return 2;}
const char *_dyld_get_image_name(uint32_t i){return cached_images[i].path;}
intptr_t _dyld_get_image_vmaddr_slide(uint32_t i){return (intptr_t)&memory[i*4096]-(intptr_t)(cached_images[i].instructions[0]&~16383ULL);}
int32_t vm_region_64(uint32_t task,uint64_t *start,uint64_t *length,int32_t flavor,int32_t *info,uint32_t *count,uint32_t *object)
{assert(task==1&&flavor==9&&*count==9&&(*start&16383)==0);*length=16384;info[0]=1;info[4]=1;*object=0;return 0;}
int32_t vm_region_recurse_64(uint32_t task,uint64_t *start,uint64_t *length,uint32_t *depth,int32_t *info,uint32_t *count)
{assert(task==1&&*count==12&&(*start&16383)==0);++region_calls;*length=16384;info[8]=*depth<(uint32_t)nested;info[0]=info[8]?1:leaf_protection;return region_failure;}
int32_t vm_protect(uint32_t task,uint64_t address,uint64_t length,int32_t maximum,int32_t protection)
{assert(task==1&&length==16384&&maximum==0&&(address&16383)==0);assert(protection==23||protection==5);++protect_calls;return protection==23?protect_failure:restore_failure;}
int32_t mach_port_deallocate(uint32_t a,uint32_t b){(void)a;(void)b;return 0;}
void sys_icache_invalidate(void *p,size_t n){assert(((uintptr_t)p&16383)==0&&n==16384);++flush_calls;}
void syslog(int p,const char *f,...){assert(p==5&&f);error_value=99;}
static uint32_t *site(unsigned image,unsigned word){return (uint32_t *)(cached_images[image].instructions[word]+_dyld_get_image_vmaddr_slide(image));}
static void reset(void){memset(memory,0,sizeof(memory));for(unsigned j=0;j<2;++j)for(unsigned i=0;i<4;++i)*site(j,i)=i&1?0x52800005:0x52800061;protect_failure=restore_failure=protect_calls=flush_calls=0;region_failure=region_calls=0;leaf_protection=5;nested=1;diagnostic_length=0;diagnostic[0]=0;error_value=13;program="atc";option="1";}
int main(void){
 reset();install_cached_deadlines();assert(error_value==13&&protect_calls==4&&flush_calls==2);
 assert(region_calls==4&&!file_open&&strstr(diagnostic,"version=i4-08")&&strstr(diagnostic,"complete=1"));
 assert(strstr(diagnostic,"protection=1 submap=1")&&strstr(diagnostic,"depth=1 protection=5 submap=0"));
 for(unsigned j=0;j<2;++j)for(unsigned i=0;i<4;++i)assert(*site(j,i)==(i&1?0x52827105:0x52802261));
 reset();program="unrelated";install_cached_deadlines();assert(protect_calls==0&&error_value==13);
 reset();option="0";install_cached_deadlines();assert(protect_calls==0);
 for(unsigned word=0;word<4;++word){reset();*site(0,word)=0;assert(install_cache_image(&cached_images[0],_dyld_get_image_vmaddr_slide(0))==-2);assert(protect_calls==0&&flush_calls==0);}
 reset();protect_failure=2;assert(install_cache_image(&cached_images[0],_dyld_get_image_vmaddr_slide(0))==-4);assert(flush_calls==0&&*site(0,0)==0x52800061);
 reset();restore_failure=2;assert(install_cache_image(&cached_images[0],_dyld_get_image_vmaddr_slide(0))==-5);assert(protect_calls==2&&flush_calls==1);
 reset();nested=0;assert(install_cache_image(&cached_images[0],_dyld_get_image_vmaddr_slide(0))==1&&region_calls==1);
 reset();nested=2;assert(install_cache_image(&cached_images[0],_dyld_get_image_vmaddr_slide(0))==1&&region_calls==3);
 reset();region_failure=1;assert(install_cache_image(&cached_images[0],_dyld_get_image_vmaddr_slide(0))==-3&&protect_calls==0);
 reset();leaf_protection=1;assert(install_cache_image(&cached_images[0],_dyld_get_image_vmaddr_slide(0))==-3&&protect_calls==0);
 puts("PASS: 13 cases; nested submaps, leaf permissions, AFC diagnostics, exact edits and transport/protection failures");return 0;
}
