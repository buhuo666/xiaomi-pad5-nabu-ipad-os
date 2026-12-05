/* Exercise the actual interposer's process/call selection and reply contract. */
#include <assert.h>
#include <stdio.h>
#include <string.h>

#define mach_msg fixture_mach_msg
#define write fixture_write
#define NABU_CHECKPOINT_CACHE_REFRESH 1
#include "../src/lockdown_fairplay_timeout.c"
#undef mach_msg
#undef write

static const char *fixture_program="";
static const char *fixture_image="";
static intptr_t fixture_slide=0x370000;
static int fixture_errno;
static int32_t fixture_result;
static unsigned calls, cases;
static unsigned refresh_calls;
static nabu_mach_header captured_message;
static uint32_t captured_arguments[6];

int *__error(void) { return &fixture_errno; }
void nabu_refresh_checkpoint_once(void) { assert(fixture_errno==47); ++refresh_calls; }
const char *getprogname(void) { return fixture_program; }
uint32_t _dyld_image_count(void) { return 2; }
const char *_dyld_get_image_name(uint32_t i)
{
    return i ? fixture_image : "/usr/lib/libSystem.B.dylib";
}
intptr_t _dyld_get_image_vmaddr_slide(uint32_t i)
{
    assert(i==1);
    return fixture_slide;
}
long fixture_write(int fd, const void *buffer, size_t size)
{
    assert(fd==2 && buffer && size);
    fixture_errno=99; /* Trace output must not change the caller's errno. */
    return (long)size;
}
void syslog(int priority, const char *format, ...)
{
    assert(priority==5 && !strcmp(format,"%s"));
    fixture_errno=98;
}
int32_t fixture_mach_msg(nabu_mach_header *message, uint32_t options,
    uint32_t send_size, uint32_t receive_size, uint32_t receive_name,
    uint32_t timeout, uint32_t notify)
{
    ++calls;
    if (message) captured_message=*message;
    uint32_t args[]={options,send_size,receive_size,receive_name,timeout,notify};
    memcpy(captured_arguments,args,sizeof(args));
    if (message && fixture_result==0) message->id+=100;
    fixture_errno=47;
    return fixture_result;
}

static void select_program(const char *program, const char *image)
{
    enabled=0;
    target_name=0;
    target_image=0;
    primary_offset=fallback_offset=0;
    hwinfo_call_return=hwinfo_fallback_return=0;
    fixture_program=program;
    fixture_image=image;
    fixture_errno=13;
    setup();
    assert(fixture_errno==13);
}

static void check(int32_t id, uintptr_t caller, uint32_t options,
    uint32_t send_size, uint32_t receive_size, uint32_t timeout,
    int32_t result, int selected)
{
    nabu_mach_header message={0x1513,24,101,102,103,id};
    nabu_mach_header original=message;
    fixture_result=result;
    unsigned before=calls;
    unsigned refresh_before=refresh_calls;
    int32_t actual=call_with_deadline(&message,options,send_size,receive_size,
                                    104,timeout,105,caller);
    assert(calls==before+1 && actual==result && fixture_errno==47);
    assert(refresh_calls==refresh_before+(selected && result==0 && id==1200 && !strcmp(fixture_program,"lockdownd")));
    assert(memcmp(&captured_message,&original,sizeof(original))==0);
    if (result==0) original.id+=100;
    assert(memcmp(&message,&original,sizeof(original))==0);
    assert(captured_arguments[0]==(selected ? options|0x110 : options));
    assert(captured_arguments[1]==send_size && captured_arguments[2]==receive_size);
    assert(captured_arguments[3]==104 && captured_arguments[5]==105);
    const uint32_t expected_deadline=!strcmp(fixture_program,"lockdownd") ? 30000 : 5000;
    assert(captured_arguments[4]==(selected ? expected_deadline : timeout));
    ++cases;
}

int main(void)
{
    (void)interposer;
    const char *programs[]={"lockdownd","checkpointd","atc"};
    const char *images[]={"/usr/libexec/lockdownd","/usr/libexec/checkpointd",
        "/System/Library/SyncBundles/AirFair.syncBundle/AirFair"};
    const uintptr_t primary[]={0x10002bdd8ULL,0x1000036d8ULL,0x462c};
    const uintptr_t fallback[]={0x10002b844ULL,0x100003524ULL,0x4098};
    const int32_t fallback_ids[]={1200,1202,1200};
    const uint32_t fallback_sends[]={64,84,64}, fallback_receives[]={220,80,220};
    for (unsigned i=0;i<3;++i) {
        select_program(programs[i],images[i]);
        assert(enabled);
        assert(hwinfo_call_return==primary[i]+fixture_slide);
        assert(hwinfo_fallback_return==fallback[i]+fixture_slide);
        uintptr_t p=hwinfo_call_return, f=hwinfo_fallback_return;
        check(1203,p,3,24,60,0,0x10004003,1);
        check(fallback_ids[i],f,3,fallback_sends[i],fallback_receives[i],0,0x10004003,1);
        check(1203,p,3,24,60,0,0x10000004,1);
        check(fallback_ids[i],f,3,fallback_sends[i],fallback_receives[i],0,0x10000004,1);
        check(1203,p,3,24,60,0,0,1);
        check(fallback_ids[i],f,3,fallback_sends[i],fallback_receives[i],0,0,1);
        check(1203,p+4,3,24,60,0,0,0);
        check(1203,p-fixture_slide,3,24,60,0,0,0);
        check(1200,p,3,24,60,0,0,0);
        check(1201,f,3,64,220,0,0,0);
        check(i==1 ? 1200 : 1202,f,3,fallback_sends[i],fallback_receives[i],0,0,0);
        check(1203,p,0x103,24,60,900,0,0);
        check(1203,p,0x13,24,60,900,0,0);
        check(1203,p,3,24,60,900,0,0);
        check(1203,p,3,25,60,0,0,0);
        check(1203,p,3,24,61,0,0,0);
    }
    select_program("atc","/usr/libexec/atc");
    assert(!enabled);
    check(1203,0x462c+fixture_slide,3,24,60,0,0,0);
    fixture_image=images[2]; /* AirFair appears after the constructor. */
    check(1203,0x462c+fixture_slide,3,24,60,0,0x10000004,1);
    assert(enabled);
    check(1200,0x4098+fixture_slide,3,64,220,0,0x10004003,1);
    select_program("checkpointd","/usr/libexec/lockdownd");
    assert(!enabled);
    check(1203,0x1000036d8ULL+fixture_slide,3,24,60,0,0,0);
    select_program("unrelated","/usr/libexec/checkpointd");
    assert(!enabled);
    check(1203,0x1000036d8ULL+fixture_slide,3,24,60,0,0,0);
    select_program("checkpointd","/usr/libexec/checkpointd");
    fixture_result=0x10000003;
    assert(call_with_deadline(0,3,24,60,104,0,105,hwinfo_call_return)==fixture_result);
    assert(captured_arguments[0]==3 && captured_arguments[4]==0);
    ++cases;
    printf("PASS: %u cases; exact processes/callers, ASLR, real replies/errors and errno preserved\n",cases);
    return 0;
}
