#include <assert.h>
#include <stdio.h>
#include <string.h>
#define open fixture_open
#define close fixture_close
#define rename fixture_rename
#define write fixture_write
#include "../src/checkpoint_cache_refresh.c"
#undef open
#undef close
#undef rename
#undef write

static const char *program="";
static int error_value,backup_exists,cache_exists,open_error,rename_error;
static unsigned opens,renames,closes,cases;
const char *getprogname(void){return program;}
int *__error(void){return &error_value;}
int fixture_open(const char *path,int flags,...){
    assert(!strcmp(path,backup_path)&&flags==0);++opens;
    if(backup_exists)return 17;
    error_value=open_error?open_error:2;return -1;
}
int fixture_close(int fd){assert(fd==17);++closes;error_value=81;return 0;}
int fixture_rename(const char *old,const char *new_path){
    assert(!strcmp(old,cache_path)&&!strcmp(new_path,backup_path));
    assert(!backup_exists);++renames;
    if(rename_error||!cache_exists){error_value=rename_error?rename_error:2;return -1;}
    backup_exists=1;cache_exists=0;return 0;
}
long fixture_write(int fd,const void *buffer,size_t size){assert(fd==2&&buffer&&size);error_value=82;return (long)size;}
void syslog(int priority,const char *format,...){assert(priority==5&&!strcmp(format,"%s"));error_value=83;}
static void run(void){error_value=47;nabu_refresh_checkpoint_once();assert(error_value==47);++cases;}
int main(void){
    cache_exists=1;
    program="atc";run();assert(!opens&&!renames);
    program="checkpointd";run();assert(!opens&&!renames);
    program="lockdownd-other";run();assert(!opens&&!renames);
    program="lockdownd";run();assert(renames==1&&backup_exists&&!cache_exists);
    cache_exists=1;run();assert(renames==1&&cache_exists&&backup_exists&&closes==1);
    backup_exists=0;open_error=13;run();assert(renames==1&&cache_exists);
    open_error=0;rename_error=13;run();assert(renames==2&&cache_exists&&!backup_exists);
    rename_error=0;cache_exists=0;run();assert(renames==3&&!cache_exists&&!backup_exists);
    printf("PASS: %u cases; exact target, preserved backup, no repeated retirement, errors and errno retained\n",cases);
}
