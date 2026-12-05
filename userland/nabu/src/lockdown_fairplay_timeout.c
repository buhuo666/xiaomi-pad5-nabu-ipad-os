/* Give the stock 20F66 Lockdown/checkpointd HWInfo RPCs send/receive deadlines.
 * Their native error handling can continue when fairplayd cannot initialize.
 * No reply, identity, certificate, or authentication result is synthesized.
 */
#include <stdint.h>
#include <stddef.h>
#include <stdarg.h>

typedef struct {
    uint32_t bits, size, remote_port, local_port, voucher_port;
    int32_t id;
} nabu_mach_header;
extern int32_t mach_msg(nabu_mach_header *, uint32_t, uint32_t, uint32_t,
                        uint32_t, uint32_t, uint32_t);
extern int *__error(void);
extern int vsnprintf(char *, size_t, const char *, va_list);
extern long write(int, const void *, size_t);
extern void syslog(int, const char *, ...);
extern const char *getprogname(void);
extern uint32_t _dyld_image_count(void);
extern intptr_t _dyld_get_image_vmaddr_slide(uint32_t);
extern const char *_dyld_get_image_name(uint32_t);
#ifdef NABU_CHECKPOINT_CACHE_REFRESH
extern void nabu_refresh_checkpoint_once(void);
#endif

static int enabled;
static uintptr_t hwinfo_call_return;
static uintptr_t hwinfo_fallback_return;
static const char *target_name;
static const char *target_image;
static uintptr_t primary_offset, fallback_offset;
static int32_t fallback_id;
static uint32_t fallback_send_size, fallback_receive_size;
enum { SEND_TIMEOUT = 0x10, RECEIVE_TIMEOUT = 0x100,
       HWINFO_TIMEOUT_MS = 5000, LOCKDOWN_HWINFO_TIMEOUT_MS = 30000 };

static int equal(const char *a, const char *b)
{
    if (!a || !b) return 0;
    while (*a && *a==*b) { ++a; ++b; }
    return *a==*b;
}

static uint32_t deadline_ms(void)
{
    /* i4-11: both five-second boot queries expired before fairplayd completed
     * its container lookup. Keep the existing short deadlines in other clients. */
    return equal(target_name,"lockdownd") ? LOCKDOWN_HWINFO_TIMEOUT_MS : HWINFO_TIMEOUT_MS;
}

static void trace(const char *format, ...)
{
    int saved=*__error();
    char text[256];
    va_list args;
    va_start(args,format);
    int n=vsnprintf(text,sizeof(text),format,args);
    va_end(args);
    if (n>0) {
        write(2,text,(size_t)n<sizeof(text) ? (size_t)n : sizeof(text)-1);
        syslog(5,"%s",text);
    }
    *__error()=saved;
}

static void locate_image(void)
{
    int saved=*__error();
    for (uint32_t i=0;i<_dyld_image_count();++i) {
        if (!equal(_dyld_get_image_name(i),target_image)) continue;
        hwinfo_call_return=primary_offset+_dyld_get_image_vmaddr_slide(i);
        hwinfo_fallback_return=fallback_offset+_dyld_get_image_vmaddr_slide(i);
        enabled=1;
        trace("NABU LOCKDOWN TIMEOUT: process=%s HWInfo RPC send/receive deadlines=%u ms enabled\n",target_name,deadline_ms());
        break;
    }
    *__error()=saved;
}

__attribute__((constructor)) static void setup(void)
{
    int saved=*__error();
    const char *program=getprogname();
    const char *image=0;
    uintptr_t primary=0, fallback=0;
    if (equal(program,"lockdownd")) {
        image="/usr/libexec/lockdownd";
        primary=0x10002bdd8ULL;
        fallback=0x10002b844ULL;
        fallback_id=1200;
        fallback_send_size=64;
        fallback_receive_size=220;
    } else if (equal(program,"checkpointd")) {
        image="/usr/libexec/checkpointd";
        primary=0x1000036d8ULL;
        fallback=0x100003524ULL;
        fallback_id=1202;
        fallback_send_size=84;
        fallback_receive_size=80;
    } else if (equal(program,"atc")) {
        image="/System/Library/SyncBundles/AirFair.syncBundle/AirFair";
        primary=0x462c;
        fallback=0x4098;
        fallback_id=1200;
        fallback_send_size=64;
        fallback_receive_size=220;
    }
    if (image) {
        target_name=program;
        target_image=image;
        primary_offset=primary;
        fallback_offset=fallback;
        locate_image();
    }
    *__error()=saved;
}

static int32_t call_with_deadline(nabu_mach_header *message, uint32_t options,
    uint32_t send_size, uint32_t receive_size, uint32_t receive_name,
    uint32_t timeout, uint32_t notify, uintptr_t caller)
{
    /* AirFair is dlopened after atc's injected-library constructor has run. */
    if (!enabled && target_image && message && options==3 && timeout==0 &&
        ((message->id==1203 && send_size==24 && receive_size==60) ||
         (message->id==fallback_id && send_size==fallback_send_size && receive_size==fallback_receive_size)))
        locate_image();
    const int selected=enabled && message && options==3 && timeout==0 &&
        ((caller==hwinfo_call_return && message->id==1203 && send_size==24 && receive_size==60) ||
         (caller==hwinfo_fallback_return && message->id==fallback_id &&
          send_size==fallback_send_size && receive_size==fallback_receive_size));
    const int32_t message_id=selected ? message->id : 0;
    if (selected) {
        /* A full fairplayd queue can block in send before receive's deadline starts. */
        options|=SEND_TIMEOUT|RECEIVE_TIMEOUT;
        timeout=deadline_ms();
        trace("NABU LOCKDOWN TIMEOUT: process=%s HWInfo request=%d entering bounded send/receive deadline=%u ms\n",target_name,message_id,timeout);
    }
    int32_t result=mach_msg(message,options,send_size,receive_size,receive_name,timeout,notify);
    if (selected)
        trace("NABU LOCKDOWN TIMEOUT: process=%s request=%d original mach_msg result=%#x\n",target_name,message_id,(uint32_t)result);
#ifdef NABU_CHECKPOINT_CACHE_REFRESH
    /* Retire the old cache only after the original HWInfo RPC can be received.
     * This keeps a fresh checkpoint query from racing FairPlay's cold startup. */
    if (selected && result==0 && message_id==1200 && equal(target_name,"lockdownd"))
        nabu_refresh_checkpoint_once();
#endif
    return result;
}

static int32_t bounded_mach_msg(nabu_mach_header *message, uint32_t options,
    uint32_t send_size, uint32_t receive_size, uint32_t receive_name,
    uint32_t timeout, uint32_t notify)
{
    return call_with_deadline(message,options,send_size,receive_size,receive_name,
        timeout,notify,(uintptr_t)__builtin_return_address(0));
}

#ifdef __APPLE__
__attribute__((used,section("__DATA,__interpose")))
#else
__attribute__((used))
#endif
static const struct { const void *replacement, *original; } interposer = {
    (const void *)&bounded_mach_msg, (const void *)&mach_msg
};
