/* Read-only, bounded stack samples of a selected stock device service.
 * No thread suspension, target writes, pairing requests, or account/key reads.
 * Mach ABI: XNU 8796 mach/task_info.h, mach/arm/_structs.h, thread_info.h.
 */
#include <stdint.h>
#include <stddef.h>
extern void xpc_transactions_enable(void);
extern void xpc_transaction_begin(void);
extern void xpc_transaction_end(void);

extern int printf(const char *, ...) __attribute__((format(printf, 1, 2)));
extern int fflush(void *);
extern int strcmp(const char *, const char *);
extern unsigned sleep(unsigned), alarm(unsigned);
extern int proc_listpids(uint32_t, uint32_t, void *, int);
extern int proc_name(int, void *, uint32_t);
extern int proc_pidinfo(int, int, uint64_t, void *, int);
extern int sysctlbyname(const char *, void *, size_t *, void *, size_t);
extern int csops_audittoken(int,unsigned,void *,size_t,void *);
extern int csops(int,unsigned,void *,size_t);
extern int *__error(void);
static const char *sample_program="lockdownd";
static const char *sample_image="/usr/libexec/lockdownd";

typedef uint32_t port_t;
extern port_t mach_task_self(void);
extern int task_for_pid(port_t, int, port_t *);
extern int task_threads(port_t, port_t **, uint32_t *);
extern int task_info(port_t, uint32_t, int32_t *, uint32_t *);
extern int thread_info(port_t, uint32_t, int32_t *, uint32_t *);
extern int thread_get_state(port_t, int, uint32_t *, uint32_t *);
extern int mach_vm_read_overwrite(port_t, uint64_t, uint64_t, uint64_t, uint64_t *);
extern int mach_vm_deallocate(port_t, uint64_t, uint64_t);
extern int mach_port_deallocate(port_t, port_t);

/* task_info.h packs its exported structures to four bytes. */
struct __attribute__((packed, aligned(4))) task_dyld_info_abi {
    uint64_t address, size;
    int32_t format;
};
struct arm_thread_state64_abi {
    uint64_t x[29], fp, lr, sp, pc;
    uint32_t cpsr, pad;
};
struct thread_identifier_info_abi {
    uint64_t thread_id, thread_handle, dispatch_qaddr;
};
/* Stable prefix of dyld_all_image_infos through version 15. */
struct dyld_images_prefix {
    uint32_t version, count;
    uint64_t images;
    uint8_t unused[136];
    uint64_t cache_slide;
    uint8_t cache_uuid[16];
    uint64_t cache_base;
};
struct dyld_image_info_abi { uint64_t base, path, mod_date; };
/* XNU 8796 proc_info.h: PROC_PIDTASKINFO=4, six uint64s and twelve int32s. */
struct proc_taskinfo_abi { uint64_t times_and_sizes[6]; int32_t counters[12]; };
struct proc_uniqueinfo_abi { uint8_t uuid[16];uint64_t unique,parent_unique;int32_t version;uint32_t reserved;uint64_t rest[2]; };
_Static_assert(sizeof(struct proc_taskinfo_abi) == 96, "PROC_PIDTASKINFO_SIZE");
_Static_assert(sizeof(struct proc_uniqueinfo_abi) == 56, "PROC_PIDUNIQIDENTIFIERINFO_SIZE");

_Static_assert(sizeof(struct task_dyld_info_abi) == 20, "TASK_DYLD_INFO_COUNT=5");
_Static_assert(sizeof(struct arm_thread_state64_abi) == 272, "ARM_THREAD_STATE64_COUNT=68");
_Static_assert(offsetof(struct arm_thread_state64_abi, pc) == 256, "ARM64 PC offset");
_Static_assert(sizeof(struct thread_identifier_info_abi) == 24, "THREAD_IDENTIFIER_INFO_COUNT=6");
_Static_assert(offsetof(struct dyld_images_prefix, cache_slide) == 152, "dyld cache slide offset");
_Static_assert(offsetof(struct dyld_images_prefix, cache_base) == 176, "dyld cache base offset");

static int read_target(port_t task, uint64_t address, void *destination, size_t length)
{
    uint64_t actual = 0;
    int kr = mach_vm_read_overwrite(task, address, length, (uint64_t)(uintptr_t)destination, &actual);
    if (kr || actual != length) {
        printf("NABU LOCKSTACK: read address=0x%llx bytes=%lu kr=%d actual=%llu\n",
               (unsigned long long)address, (unsigned long)length, kr, (unsigned long long)actual);
        return 0;
    }
    return 1;
}

static void sample_images(port_t task)
{
    struct task_dyld_info_abi info = {0};
    uint32_t count = 5;
    int kr = task_info(task, 17, (int32_t *)&info, &count);
    printf("NABU LOCKSTACK: TASK_DYLD_INFO kr=%d count=%u address=0x%llx size=%llu format=%d\n",
           kr, count, (unsigned long long)info.address, (unsigned long long)info.size, info.format);
    if (kr || info.format != 1) return;
    struct dyld_images_prefix images;
    if (!read_target(task, info.address, &images, sizeof(images))) return;
    printf("NABU LOCKSTACK: DYLD version=%u images=%u cache_slide=0x%llx cache_base=0x%llx\n",
           images.version, images.count, (unsigned long long)images.cache_slide,
           (unsigned long long)images.cache_base);
    if(!strcmp(sample_program,"atc")){
        static const uint64_t sites[]={0x1c5013b70ULL,0x1c5013b7cULL,0x1c50135dcULL,0x1c50135e8ULL,
                                      0x19fefb914ULL,0x19fefb920ULL,0x19fefb380ULL,0x19fefb38cULL};
        for(unsigned i=0;i<sizeof(sites)/sizeof(sites[0]);++i){
            uint32_t word;
            if(read_target(task,sites[i]+images.cache_slide,&word,sizeof(word)))
                printf("NABU LOCKSTACK: ATC_TIMEOUT original=0x%llx word=0x%08x\n",(unsigned long long)sites[i],word);
        }
    }
    /* dyld may be changing its image list while this process keeps running. */
    if (!images.images) return;
    for (uint32_t i = 0; i < images.count; ++i) {
        struct dyld_image_info_abi image;
        char path[256] = {0};
        if (!read_target(task, images.images + i * sizeof(image), &image, sizeof(image))) break;
        if (images.cache_base && image.base>=images.cache_base) continue;
        if (!read_target(task, image.path, path, sizeof(path) - 1)) continue;
        printf("NABU LOCKSTACK: IMAGE path=%s base=0x%llx main=%d\n", path,
               (unsigned long long)image.base, !strcmp(path,sample_image));
        if(!strcmp(path,"/redwood/lib/libnabu.input.dylib")) {
            /* Retained INT336/344 input dylib: llvm-nm globals at c1a0/c1a4.
             * Report server mode/orientation without touch coordinates. */
            int32_t mode=0,orientation=0;
            int mr=read_target(task,image.base+0xc1a0,&mode,sizeof(mode));
            int gr=read_target(task,image.base+0xc1a4,&orientation,sizeof(orientation));
            printf("NABU LOCKSTACK: INPUT_STATE mode_read=%d touch_mode=%#x orientation_read=%d orientation=%d\n",mr,(unsigned)mode,gr,orientation);
        }
    }
}

static void sample_thread(port_t task, port_t thread, uint32_t index)
{
    struct thread_identifier_info_abi identity = {0};
    uint32_t id_count = 6;
    int id_kr = thread_info(thread, 4, (int32_t *)&identity, &id_count);
    struct arm_thread_state64_abi state = {0};
    uint32_t count = 68;
    int kr = thread_get_state(thread, 6, (uint32_t *)&state, &count);
    printf("NABU LOCKSTACK: THREAD index=%u id=%llu id_kr=%d state_kr=%d count=%u pc=0x%llx lr=0x%llx sp=0x%llx fp=0x%llx\n",
           index, (unsigned long long)identity.thread_id, id_kr, kr, count,
           (unsigned long long)state.pc, (unsigned long long)state.lr,
           (unsigned long long)state.sp, (unsigned long long)state.fp);
    if (kr) return;
    uint64_t fp = state.fp;
    /* Read only the two words of each frame record; do not dump stack locals.
     * Frame records can change because the thread is deliberately not paused. */
    for (unsigned depth = 0; depth < 12 && fp; ++depth) {
        if ((fp & 15) || fp < state.sp || fp - state.sp > 8 * 1024 * 1024) break;
        uint64_t frame[2];
        if (!read_target(task, fp, frame, sizeof(frame))) break;
        printf("NABU LOCKSTACK: FRAME thread=%u depth=%u fp=0x%llx return=0x%llx next=0x%llx\n",
               index, depth, (unsigned long long)fp, (unsigned long long)frame[1],
               (unsigned long long)frame[0]);
        if (frame[0] <= fp) break;
        fp = frame[0];
    }
}

static void sample_pid(int pid, unsigned round)
{
    port_t self = mach_task_self(), task = 0;
    int kr = task_for_pid(self, pid, &task);
    printf("NABU LOCKSTACK: SAMPLE round=%u pid=%d task_for_pid=%d\n", round, pid, kr);
    fflush(0);
    if (kr) return;
    uint32_t audit[8]={0},audit_count=8;struct proc_uniqueinfo_abi unique={0};
    int ar=task_info(task,15,(int32_t *)audit,&audit_count);
    int pr=proc_pidinfo(pid,17,0,&unique,sizeof(unique));
    uint8_t header[8]={0};int direct=csops(pid,7,header,sizeof(header));int direct_error=direct?*__error():0;
    int with_audit=ar?-1:csops_audittoken(pid,7,header,sizeof(header),audit);int audit_error=ar?ar:(with_audit?*__error():0);
    printf("NABU LOCKSTACK: IDENTITY pid=%d task_audit_kr=%d task_audit_pid=%u task_audit_version=%u proc_returned=%d proc_version=%d csops_xml=%d csops_audit_xml=%d\n",pid,ar,audit[5],audit[7],pr,unique.version,direct_error,audit_error);
    sample_images(task);
    port_t *threads = 0;
    uint32_t count = 0;
    kr = task_threads(task, &threads, &count);
    printf("NABU LOCKSTACK: task_threads kr=%d count=%u\n", kr, count);
    if (!kr) {
        for (uint32_t i = 0; i < count; ++i) {
            sample_thread(task, threads[i], i);
            mach_port_deallocate(self, threads[i]);
        }
        mach_vm_deallocate(self, (uint64_t)(uintptr_t)threads, count * sizeof(*threads));
    }
    mach_port_deallocate(self, task);
    fflush(0);
}

int main(int argc, char **argv)
{
    int services_early=argc==2&&!strcmp(argv[1],"ServicesEarly");
    int early = argc == 2 && (!strcmp(argv[1], "SpringBoardEarly")||services_early);
    int immediate = argc == 2 && !strcmp(argv[1], "SpringBoardNow");
    if (argc==2 && !strcmp(argv[1],"atc")) {
        sample_program="atc";
        sample_image="/usr/libexec/atc";
    } else if (argc==2 && !strcmp(argv[1],"backboardd")) {
        sample_program="backboardd";
        sample_image="/usr/libexec/backboardd";
        immediate=1;
    } else if (argc==2 && !strcmp(argv[1],"sensorhub-owner")) {
        sample_program="sensorhub-owner";
        sample_image="/redwood/sbin/sensorhub-owner";
        immediate=1;
    } else if (argc==2 && (!strcmp(argv[1],"SpringBoard") || early || immediate)) {
        sample_program="SpringBoard";
        sample_image="/System/Library/CoreServices/SpringBoard.app/SpringBoard";
    } else if (argc!=1) {
        return 2;
    }
    xpc_transactions_enable();
    xpc_transaction_begin();
    char boot[64] = {0}; size_t boot_size = sizeof(boot);
    int boot_error = sysctlbyname("kern.bootsessionuuid", boot, &boot_size, 0, 0);
    printf("NABU LOCKSTACK: boot_session_uuid=%s errno=%d\n", boot, boot_error ? *__error() : 0);
    printf("NABU LOCKSTACK: target=%s image=%s\n",sample_program,sample_image);
    unsigned delay=early ? 15 : ((!strcmp(sample_program,"atc") || immediate) ? 0 : 60);
    printf("NABU LOCKSTACK: scheduled after %u seconds; no thread suspension\n",delay);
    fflush(0);
    if (delay) sleep(delay);
    alarm(services_early?90:45);
    unsigned rounds=services_early?6:3;
    static const unsigned service_intervals[]={5,5,10,10,15};
    for (unsigned round = 0; round < rounds; ++round) {
        int pids[1024];
        int bytes = proc_listpids(1, 0, pids, sizeof(pids)), found = 0;
        printf("NABU LOCKSTACK: proc_listpids round=%u bytes=%d errno=%d\n", round, bytes, *__error());
        for (int i = 0; i < bytes / (int)sizeof(pids[0]); ++i) {
            char name[64] = {0};
            if ((early || immediate) && pids[i] > 0 && proc_name(pids[i], name, sizeof(name)) > 0) {
                struct proc_taskinfo_abi memory = {0};
                int count = proc_pidinfo(pids[i], 4, 0, &memory, sizeof(memory));
                printf("NABU LOCKSTACK: MEMORY round=%u pid=%d name=%s returned=%d virtual=%llu resident=%llu threads=%d\n",
                    round, pids[i], name, count, (unsigned long long)memory.times_and_sizes[0],
                    (unsigned long long)memory.times_and_sizes[1], memory.counters[9]);
            }
            if (pids[i] > 0 && proc_name(pids[i], name, sizeof(name)) > 0 &&
                (!strcmp(name, sample_program)||(services_early&&(!strcmp(name,"backboardd")||!strcmp(name,"sensorhub-owner"))))) {
                found = 1;
                const char *saved_program=sample_program,*saved_image=sample_image;
                if(services_early&&!strcmp(name,"backboardd")){sample_program="backboardd";sample_image="/usr/libexec/backboardd";}
                else if(services_early&&!strcmp(name,"sensorhub-owner")){sample_program="sensorhub-owner";sample_image="/redwood/sbin/sensorhub-owner";}
                sample_pid(pids[i], round);
                sample_program=saved_program;sample_image=saved_image;
            }
        }
        if (!found) printf("NABU LOCKSTACK: %s not found round=%u\n", sample_program, round);
        fflush(0);
        if (round+1<rounds) sleep(services_early?service_intervals[round]:5);
    }
    printf("NABU LOCKSTACK: COMPLETE\n");
    fflush(0);
    xpc_transaction_end();
    return 0;
}
