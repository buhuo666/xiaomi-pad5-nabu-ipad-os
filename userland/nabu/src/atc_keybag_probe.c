/* Observe the real Keybag client and original FairPlay prepare result.
 * Compiled only with --atc-keybag-probe. No request payload or key is logged.
 */
#include <stdint.h>
#include <stddef.h>
#include <stdarg.h>

extern const char *getprogname(void);
extern void *dlsym(void *, const char *);
extern int open(const char *,int,...),close(int),getpid(void);
extern unsigned sleep(unsigned);
extern long write(int,const void *,size_t),lseek(int,long,int);
extern int vsnprintf(char *,size_t,const char *,va_list);
extern int *__error(void);
extern int pthread_create(void **,const void *,void *(*)(void *),void *);
extern int pthread_detach(void *);
struct DlInfo {const char *path;void *base;const char *symbol;void *address;};
extern int dladdr(const void *,struct DlInfo *);

typedef void *Id;
typedef void *Sel;
typedef unsigned char Bool;
typedef Bool (*Prepare)(Id,Sel,Id,Id,uint32_t,Id,Id *);
static Id (*get_class)(const char *);
static Sel (*get_sel)(const char *);
static Id (*object_class)(Id);
static const char *(*class_name)(Id);
static Id (*get_method)(Id,Sel);
static const char *(*method_types)(Id);
static void *(*method_imp)(Id);
static void *(*set_imp)(Id,void *);
static void *send;
static Prepare original_prepare;
static unsigned calls;
static int output=-1;

static int equal(const char *a,const char *b)
{if(!a||!b)return 0;while(*a&&*a==*b){++a;++b;}return *a==*b;}

static void report(const char *format,...)
{
    char line[1024];va_list args;va_start(args,format);
    int n=vsnprintf(line,sizeof(line),format,args);va_end(args);
    if(n<=0)return;
    if((size_t)n>=sizeof(line))n=sizeof(line)-1;
    if(output>=0){write(output,line,(size_t)n);write(output,"\n",1);}
}

static long file_length(const char *path)
{
    int fd=open(path,0);
    if(fd<0)return -1;
    long n=lseek(fd,0,2);close(fd);return n;
}

static Bool observed_prepare(Id self,Sel command,Id anchor,Id progress,
                             uint32_t grappa,Id version,Id *error)
{
    int saved=*__error();
    unsigned call=__atomic_add_fetch(&calls,1,__ATOMIC_RELAXED);
    report("prepare_enter call=%u class=%s",call,class_name(object_class(self)));
    *__error()=saved;
    Bool result=original_prepare(self,command,anchor,progress,grappa,version,error);
    saved=*__error();
    Id failure=(!result&&error)?*error:0;
    long code=failure?((long (*)(Id,Sel))send)(failure,get_sel("code")):0;
    report("prepare_exit call=%u result=%u error_present=%u error_code=%ld rq_bytes=%ld sig_bytes=%ld",
        call,result,failure!=0,code,
        file_length("/var/mobile/Media/AirFair/sync/afsync.rq"),
        file_length("/var/mobile/Media/AirFair/sync/afsync.rq.sig"));
    *__error()=saved;
    return result;
}

static void snapshot(void)
{
    Id controller_class=get_class("ATClientController");
    if(!controller_class){report("snapshot controller_class=missing");return;}
    Id controller=((Id (*)(Id,Sel))send)(controller_class,get_sel("sharedInstance"));
    Id nsstring=get_class("NSString");
    Id key=((Id (*)(Id,Sel,const char *))send)(nsstring,get_sel("stringWithUTF8String:"),"Keybag");
    Id client=((Id (*)(Id,Sel,Id))send)(controller,get_sel("clientForDataclass:"),key);
    Id klass=client?object_class(client):0;
    report("snapshot controller_present=%u keybag_present=%u class=%s prepare_calls=%u",
        controller!=0,client!=0,klass?class_name(klass):"none",calls);
    const char *selectors[]={"prepareForSyncWithHostAnchor:progressCallback:error:",
        "prepareForSyncWithHostAnchor:progressCallback:grappaID:hostVersion:error:"};
    for(unsigned i=0;i<2;++i){
        Sel selector=get_sel(selectors[i]);
        Bool responds=client?((Bool (*)(Id,Sel,Sel))send)(client,get_sel("respondsToSelector:"),selector):0;
        Id method=klass?get_method(klass,selector):0;
        void *imp=method?method_imp(method):0;
        struct DlInfo info={0};
        int located=imp?dladdr(imp,&info):0;
        report("method kind=%s responds=%u present=%u encoding=%s imp=%p image=%s base=%p",
            i?"long":"short",responds,method!=0,method?method_types(method):"none",
            imp,located?info.path:"none",located?info.base:0);
    }
}

static void *worker(void *unused)
{
    (void)unused;
    /* Let stock ATC complete its usual client discovery before querying it. */
    sleep(20);
    output=open("/var/mobile/Media/nabu-atc-keybag.txt",0x601,0644);
    report("nabu_atc_keybag_probe version=1 pid=%d payload_logging=0",getpid());
    get_class=(Id (*)(const char *))dlsym((void *)(intptr_t)-2,"objc_getClass");
    get_sel=(Sel (*)(const char *))dlsym((void *)(intptr_t)-2,"sel_registerName");
    object_class=(Id (*)(Id))dlsym((void *)(intptr_t)-2,"object_getClass");
    class_name=(const char *(*)(Id))dlsym((void *)(intptr_t)-2,"class_getName");
    get_method=(Id (*)(Id,Sel))dlsym((void *)(intptr_t)-2,"class_getInstanceMethod");
    method_types=(const char *(*)(Id))dlsym((void *)(intptr_t)-2,"method_getTypeEncoding");
    method_imp=(void *(*)(Id))dlsym((void *)(intptr_t)-2,"method_getImplementation");
    set_imp=(void *(*)(Id,void *))dlsym((void *)(intptr_t)-2,"method_setImplementation");
    send=dlsym((void *)(intptr_t)-2,"objc_msgSend");
    if(!get_class||!get_sel||!object_class||!class_name||!get_method||
        !method_types||!method_imp||!set_imp||!send){report("runtime_symbols=missing");return 0;}
    snapshot();
    Id klass=get_class("FPAirFair");
    Id method=klass?get_method(klass,get_sel("prepareForSyncWithHostAnchor:progressCallback:grappaID:hostVersion:error:")):0;
    if(!method){report("hook=not_installed reason=method_missing");return 0;}
    const char *types=method_types(method);
    report("candidate class=FPAirFair encoding=%s original=%p",types,method_imp(method));
    /* Independent decoding of the original 20F66 Objective-C method list. */
    if(!equal(types,"B52@0:8@16@?24I32@36^@44")){report("hook=not_installed reason=encoding");return 0;}
    original_prepare=(Prepare)method_imp(method);
    set_imp(method,(void *)observed_prepare);
    report("hook=installed original=%p wrapper=%p",(void *)original_prepare,(void *)observed_prepare);
    return 0;
}

__attribute__((constructor)) static void start(void)
{
    if(!equal(getprogname(),"atc"))return;
    void *thread=0;
    if(!pthread_create(&thread,0,worker,0))pthread_detach(thread);
}
