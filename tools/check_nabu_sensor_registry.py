#!/usr/bin/env python3
"""Run the production registry backend against real host files through a vnode shim."""
import argparse
import json
from pathlib import Path
import subprocess
from check_darwinboot_8796 import host_command, host_path

ROOT = Path(__file__).resolve().parents[1]
SHIM = r'''
#pragma once
#include <cassert>
#include <cerrno>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>
#include <algorithm>
#include <filesystem>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
inline std::string test_root;
inline unsigned opened_nodes=0, closed_nodes=0, fsyncs=0;
inline bool fail_io_before_residual=false;
inline std::string translate(const char *path){
    const std::string root="/private/var/db/nabu-sensors";
    if(std::string(path)=="/private/var/db")return std::filesystem::path(test_root).parent_path();
    assert(std::string(path).compare(0,root.size(),root)==0);
    return test_root+std::string(path).substr(root.size());
}
constexpr int FREAD=0x40000000,FWRITE=0x20000000;
constexpr int VREG=1,VDIR=2,VLNK=3;
constexpr int VNODE_LOOKUP_NOFOLLOW=1,MNT_WAIT=1;
constexpr int IO_UNIT=1,IO_APPEND=2,UIO_READ=0,UIO_WRITE=1,UIO_SYSSPACE=0;
constexpr int ISLASTCN=1,MAKEENTRY=2,CREATE=1,DELETE=2,RENAME=3;
constexpr int VNODE_UPDATE_NAME=1,VNODE_UPDATE_PARENT=2,VNODE_UPDATE_CACHE=4;
constexpr int VNODE_READDIR_EXTENDED=1;
using vfs_context_t=void*;using user_addr_t=uintptr_t;
inline vfs_context_t vfs_context_kernel(){return reinterpret_cast<void*>(1);}
inline void *vfs_context_ucred(void*){return nullptr;}
inline void *vfs_context_proc(void*){return nullptr;}
inline void *IOMalloc(size_t n){return std::malloc(n);}
inline void IOFree(void *p,size_t){std::free(p);}
struct Node {std::string path;int fd;int type;};using vnode_t=Node*;
struct vnode_attr {uint64_t va_data_size=0;unsigned va_type=0,va_mode=0,va_uid=0,va_gid=0;timespec va_modify_time{};};
#define VATTR_INIT(a) (*(a)=vnode_attr{})
#define VATTR_WANTED(a,k) ((void)(a))
#define VATTR_IS_SUPPORTED(a,k) (true)
#define VATTR_SET(a,k,v) ((a)->k=(v))
struct componentname {uint32_t cn_nameiop=0,cn_flags=0;void *cn_reserved1=nullptr,*cn_reserved2=nullptr;char *cn_pnbuf=nullptr;int cn_pnlen=0;char *cn_nameptr=nullptr;int cn_namelen=0;uint32_t cn_hash=0,cn_consume=0;};
inline int vnode_lookup(const char *p,int flags,vnode_t *result,void*){
    std::string path=translate(p);struct stat st{};if(lstat(path.c_str(),&st))return errno;
    if((flags&VNODE_LOOKUP_NOFOLLOW)&&S_ISLNK(st.st_mode)){
        *result=new Node{path,-1,VLNK};++opened_nodes;return 0;
    }
    int fd=::open(path.c_str(),O_RDONLY);if(fd<0)return errno;
    *result=new Node{path,fd,S_ISDIR(st.st_mode)?VDIR:VREG};++opened_nodes;return 0;
}
inline int vnode_put(vnode_t v){if(v->fd>=0)::close(v->fd);delete v;++closed_nodes;return 0;}
inline int vnode_vtype(vnode_t v){return v->type;}
inline int vnode_open(const char *p,int mode,int cmode,int flags,vnode_t *result,void*){
    int access=(mode&FREAD)?((mode&FWRITE)?O_RDWR:O_RDONLY):O_WRONLY;
    std::string path=translate(p);
    int fd=::open(path.c_str(),access|(mode&(O_CREAT|O_TRUNC|O_APPEND|O_EXCL))|
        ((flags&VNODE_LOOKUP_NOFOLLOW)?O_NOFOLLOW:0),cmode);
    if(fd<0)return errno;struct stat st{};assert(!fstat(fd,&st));
    *result=new Node{path,fd,S_ISDIR(st.st_mode)?VDIR:VREG};++opened_nodes;return 0;
}
inline int vnode_close(vnode_t v,int,void*){return vnode_put(v);}
inline int vnode_getattr(vnode_t v,vnode_attr *a,void*){struct stat st{};if(fstat(v->fd,&st))return errno;a->va_data_size=st.st_size;a->va_modify_time=st.st_mtim;return 0;}
inline int vnode_setattr(vnode_t v,vnode_attr *a,void*){return ftruncate(v->fd,a->va_data_size)?errno:0;}
inline int VNOP_FSYNC(vnode_t v,int wait,void*){assert(wait==MNT_WAIT);++fsyncs;return fsync(v->fd)?errno:0;}
inline int vn_rdwr(int op,vnode_t v,char *p,int n,off_t off,int seg,int flags,void*,int *resid,void*){
    if(fail_io_before_residual)return EIO;
    assert(seg==UIO_SYSSPACE);ssize_t got;
    if(op==UIO_WRITE){if(flags&IO_APPEND)got=::write(v->fd,p,n);else got=pwrite(v->fd,p,n,off);}
    else got=pread(v->fd,p,n,off);
    if(got<0){*resid=n;return errno;}*resid=n-int(got);return 0;
}
inline void check_component(componentname *c){assert(c->cn_reserved1==vfs_context_kernel());assert(c->cn_namelen==int(strlen(c->cn_nameptr)));assert(!strchr(c->cn_nameptr,'/'));}
inline int VNOP_MKDIR(vnode_t d,vnode_t *v,componentname *c,vnode_attr *a,void*){
    check_component(c);assert(c->cn_nameiop==CREATE);std::string path=d->path+"/"+c->cn_nameptr;
    if(::mkdir(path.c_str(),a->va_mode))return errno;
    int fd=::open(path.c_str(),O_RDONLY);assert(fd>=0);*v=new Node{path,fd,VDIR};++opened_nodes;return 0;
}
inline int VNOP_RENAME(vnode_t f,vnode_t,componentname *fc,vnode_t t,vnode_t,componentname *tc,void*){
    check_component(fc);check_component(tc);return ::rename((f->path+"/"+fc->cn_nameptr).c_str(),(t->path+"/"+tc->cn_nameptr).c_str())?errno:0;
}
inline int VNOP_REMOVE(vnode_t d,vnode_t,componentname *c,int,void*){
    check_component(c);return unlink((d->path+"/"+c->cn_nameptr).c_str())?errno:0;
}
inline void cache_purge(vnode_t){}inline void cache_purge_negatives(vnode_t){}
inline void vnode_update_identity(vnode_t v,vnode_t p,const char *n,int,uint32_t,int){v->path=p->path+"/"+n;}
struct HostUio {off_t offset;uint8_t *data=nullptr;unsigned capacity=0,residual=0;};using uio_t=HostUio*;
inline uio_t uio_create(int,off_t offset,int,int){return new HostUio{offset};}
inline int uio_addiov(uio_t u,uintptr_t data,unsigned n){u->data=(uint8_t*)data;u->capacity=u->residual=n;return 0;}
inline void uio_free(uio_t u){delete u;}
inline unsigned uio_resid(uio_t u){return u->residual;}inline off_t uio_offset(uio_t u){return u->offset;}
struct direntry {uint64_t d_ino,d_seekoff;uint16_t d_reclen,d_namlen;uint8_t d_type;char d_name[1024];};
inline int VNOP_READDIR(vnode_t d,uio_t u,int flags,int *eof,int *count,void*){
    assert(flags==VNODE_READDIR_EXTENDED);std::vector<std::string> names{".",".."};
    for(auto &v:std::filesystem::directory_iterator(d->path))names.push_back(v.path().filename());
    std::sort(names.begin()+2,names.end());unsigned used=0;*count=0;
    while(size_t(u->offset)<names.size()){
        auto &name=names[u->offset];unsigned bytes=(offsetof(direntry,d_name)+name.size()+1+3)&~3u;
        if(used+bytes>u->capacity)break;direntry e{};memset(u->data+used,0,bytes);
        e.d_ino=1;e.d_reclen=bytes;e.d_namlen=name.size();
        memcpy(u->data+used,&e,offsetof(direntry,d_name));
        memcpy(u->data+used+offsetof(direntry,d_name),name.c_str(),name.size()+1);
        used+=bytes;++u->offset;++*count;
    }
    u->residual=u->capacity-used;*eof=size_t(u->offset)==names.size();return 0;
}
'''
HARNESS = r'''
#include "NabuSensorRegistryHost.h"
#include "NabuSensorRegistry.h"
#include "NabuFastRpcArchive.h"
#include <fstream>
#include <iterator>
using Bytes=std::vector<uint8_t>;
static void p32(Bytes &b,unsigned at,uint32_t v){NabuFastRpc::p32(b.data()+at,v);}
static Bytes make_archive(){
    std::vector<std::pair<std::string,Bytes>> files{
        {"/mnt/vendor/persist/sensors/registry/registry/",{}},
        {"/mnt/vendor/persist/sensors/registry/registry/cal",{'c','a','l','1'}},
        {"/mnt/vendor/persist/sensors/registry/sns_reg_version",{'1','\n'}},
        {"/vendor/etc/sensors/config/device.json",{'c','f','g'}}};
    for(unsigned i=0;i<160;++i)files.push_back({"/mnt/vendor/persist/sensors/registry/registry/item"+std::to_string(i),{'x'}});
    Bytes b(16+files.size()*264);memcpy(b.data(),"NABURPC1",8);p32(b,8,files.size());
    for(unsigned i=0;i<files.size();++i){auto &f=files[i];memcpy(b.data()+16+i*264,f.first.c_str(),f.first.size()+1);p32(b,16+i*264+256,b.size());p32(b,16+i*264+260,f.second.size());b.insert(b.end(),f.second.begin(),f.second.end());}
    p32(b,12,b.size());return b;
}
static Bytes disk(const std::string &path){std::ifstream f(path,std::ios::binary);assert(f.good());return Bytes(std::istreambuf_iterator<char>(f),{});}
int main(int argc,char **argv){
    assert(argc==2);test_root=argv[1];std::filesystem::create_directories(std::filesystem::path(test_root).parent_path());
    NabuSensorRegistry backend;char path[384];
    const char *version="/mnt/vendor/persist/sensors/registry/registry/../sns_reg_version";
    assert(!backend.local_path(version,path,sizeof path)&&std::string(path)=="/private/var/db/nabu-sensors/registry/sns_reg_version");
    assert(backend.local_path("/mnt/vendor/persist/sensors/../../evil",path,sizeof path)==EACCES);
    assert(!backend.owns("/mnt/vendor/persist/sensors-other"));
    assert(backend.local_path(version,path,10)==ENAMETOOLONG);
    Bytes bytes=make_archive();NabuFastRpc::Archive archive;assert(archive.load(bytes.data(),bytes.size()));
    int seeded=backend.initialize(archive);fprintf(stderr,"seeded result=%d files=%u\n",seeded,backend.seeded_files);
    assert(!seeded&&backend.seeded_files==162);
    assert(disk(test_root+"/registry/registry/cal")==Bytes({'c','a','l','1'}));
    assert(!std::filesystem::exists(test_root+"/vendor"));
    struct stat st{};assert(!::stat((test_root+"/registry/registry/cal").c_str(),&st)&&(st.st_mode&0777)==0600);
    void *file=nullptr;uint32_t size=0,n=0;uint8_t readback[32]{};
    assert(!backend.open(version,"r+b",file,size)&&size==2);
    assert(!backend.write(file,0,(const uint8_t*)"2\n",2,n)&&n==2);
    assert(!backend.flush(file)&&!backend.close(file));
    NabuSensorRegistry rebooted;assert(!rebooted.initialize(archive)&&rebooted.seeded_files==0);
    assert(disk(test_root+"/registry/sns_reg_version")==Bytes({'2','\n'}));
    const char *temp="/mnt/vendor/persist/sensors/registry/temp.json";
    assert(!backend.open(temp,"w+b",file,size)&&size==0);
    fail_io_before_residual=true;
    assert(backend.write(file,0,(const uint8_t*)"ABCDEFG",7,n)==EIO&&n==0);
    assert(backend.read(file,0,readback,7,n)==EIO&&n==0);
    fail_io_before_residual=false;
    assert(!backend.write(file,0,(const uint8_t*)"ABCDEFG",7,n)&&n==7);
    assert(!backend.read(file,2,readback,10,n)&&n==5&&!memcmp(readback,"CDEFG",5));
    assert(!backend.truncate(file,4)&&!backend.size(file,size)&&size==4);
    assert(!backend.close(file));
    assert(!backend.rename(temp,"/mnt/vendor/persist/sensors/registry/registry/cal"));
    assert(disk(test_root+"/registry/registry/cal")==Bytes({'A','B','C','D'}));
    assert(!backend.open("/mnt/vendor/persist/sensors/registry/registry/cal","ab+",file,size));
    assert(!backend.write(file,0,(const uint8_t*)"EF",2,n)&&n==2&&!backend.close(file));
    assert(disk(test_root+"/registry/registry/cal")==Bytes({'A','B','C','D','E','F'}));
    assert(!backend.initialize(archive)&&disk(test_root+"/registry/registry/cal")==Bytes({'A','B','C','D','E','F'}));
    assert(!backend.open(version,"rb",file,size));
    assert(backend.write(file,0,(const uint8_t*)"x",1,n)==EBADF);
    assert(backend.truncate(file,0)==EBADF);assert(!backend.close(file));
    assert(backend.open(version,"bad",file,size)==EINVAL);
    const char *sub="/mnt/vendor/persist/sensors/registry/new";
    assert(!backend.mkdir(sub,0750)&&backend.mkdir(sub,0750)==EEXIST);
    assert(!::stat((test_root+"/registry/new").c_str(),&st)&&(st.st_mode&0777)==0750);
    bool directory=false;assert(!backend.stat(sub,directory,size)&&directory&&size==0);
    int64_t seconds,nanos;assert(!backend.stat(sub,directory,size,seconds,nanos));
    assert(seconds==st.st_mtim.tv_sec&&nanos==st.st_mtim.tv_nsec);
    assert(!::stat((test_root+"/registry/registry/cal").c_str(),&st));
    assert(!backend.stat("/mnt/vendor/persist/sensors/registry/registry/cal",directory,size,seconds,nanos));
    assert(!directory&&size==6&&seconds==st.st_mtim.tv_sec&&nanos==st.st_mtim.tv_nsec);
    std::vector<std::string> names;char name[256];int result;
    for(unsigned i=0;(result=backend.list("/mnt/vendor/persist/sensors/registry/registry",i,name,sizeof name,size))>0;++i)names.push_back(name);
    assert(result==0&&names.size()==161&&std::find(names.begin(),names.end(),"cal")!=names.end());
    assert(!backend.remove("/mnt/vendor/persist/sensors/registry/registry/cal"));
    assert(backend.open("/mnt/vendor/persist/sensors/registry/registry/cal","rb",file,size)==ENOENT);
    assert(backend.remove(sub)==EISDIR);
    assert(backend.rename(version,"/vendor/etc/sensors/evil")==EACCES);
    assert(opened_nodes==closed_nodes&&fsyncs>162);
    puts("PASS: production vnode adapter with real disk seeding, retained calibration/updates across reinitialization, normal dot-dot resolution, exact read/write/append/truncate, atomic rename, mkdir/errors, multi-buffer directory enumeration, path boundary and vnode lifetime");
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    (output/'NabuSensorRegistryHost.h').write_text(SHIM, newline='\n')
    (output/'test.cpp').write_text(HARNESS, newline='\n')
    command = ['clang++-18', '-std=c++17', '-g', '-fsanitize=address,undefined',
               '-fno-omit-frame-pointer', '-fno-sanitize-recover=all', '-DNABU_SENSOR_REGISTRY_HOST=1',
               '-I'+host_path(output), '-I'+host_path(ROOT/'patches/nabu-sensors'),
               host_path(ROOT/'patches/nabu-sensors/NabuSensorRegistry.cpp'),
               host_path(output/'test.cpp'), '-o', host_path(output/'registry-test')]
    compiled = subprocess.run(host_command(command), capture_output=True)
    (output/'compile.log').write_bytes(compiled.stdout+compiled.stderr)
    compiled.check_returncode()
    temporary = subprocess.run(host_command(['mktemp','-d','/tmp/nabu-registry-XXXXXXXX']),
                               capture_output=True,check=True).stdout.decode().strip()
    data_root=temporary+'/nabu-sensors'
    result = subprocess.run(host_command([host_path(output/'registry-test'),data_root]),capture_output=True)
    (output/'test.log').write_bytes(result.stdout+result.stderr)
    report = {'passed':result.returncode==0,'device_execution':False,
              'scope':'Production registry source with POSIX-backed vnode shim; native ARM64 compiled separately',
              'data_root':data_root,'stdout':result.stdout.decode(errors='replace')}
    (output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))
    result.check_returncode()

if __name__=='__main__':main()
