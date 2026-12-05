/* One-time retirement of the observed incomplete Checkpoint cache for i4-13.
 * Preserve it by rename; original checkpointd must generate every new value.
 */
#include <stddef.h>
extern const char *getprogname(void);
extern int open(const char *, int, ...);
extern int close(int);
extern int rename(const char *, const char *);
extern int *__error(void);
extern int snprintf(char *, size_t, const char *, ...);
extern long write(int, const void *, size_t);
extern void syslog(int, const char *, ...);

static const char cache_path[]="/private/var/mobile/Library/Caches/Checkpoint.plist";
static const char backup_path[]="/private/var/mobile/Library/Caches/Checkpoint.plist.nabu-i4-13-before";

static void report(const char *action,int result,int error)
{
    char line[192];
    int count=snprintf(line,sizeof(line),"NABU CHECKPOINT REFRESH: action=%s result=%d errno=%d\n",action,result,error);
    if(count>0) {
        write(2,line,(size_t)count<sizeof(line)?(size_t)count:sizeof(line)-1);
        syslog(5,"%s",line);
    }
}

void nabu_refresh_checkpoint_once(void)
{
    const char *name=getprogname(),*expected="lockdownd";
    if(!name)return;
    while(*name && *name==*expected){++name;++expected;}
    if(*name!=*expected)return;
    int saved=*__error();
    int fd=open(backup_path,0);
    if(fd>=0) {
        close(fd);
        report("backup-already-present",0,0);
    } else if(*__error()!=2) {
        report("backup-check-failed",-1,*__error());
    } else {
        int result=rename(cache_path,backup_path);
        int error=result?*__error():0;
        report("retire-incomplete-cache",result,error);
    }
    *__error()=saved;
}
