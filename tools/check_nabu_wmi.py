#!/usr/bin/env python3
"""Replay WCN399x WMI service-ready, host-memory INIT and unified READY wire protocols."""
import argparse
import json
from pathlib import Path
import subprocess
from check_darwinboot_8796 import host_command, host_path
ROOT=Path(__file__).resolve().parents[1]
HARNESS=r'''
#include <cassert>
#include <cstdio>
#include <vector>
#include "NabuWmi.h"
using V=std::vector<uint8_t>;
static void word(V &v,unsigned off,uint32_t w){for(unsigned i=0;i<4;++i)v[off+i]=w>>(8*i);}
static void tlv(V &v,unsigned tag,const V &p){unsigned n=v.size();v.resize(n+4+p.size());v[n]=p.size();v[n+1]=p.size()>>8;v[n+2]=tag;v[n+3]=tag>>8;memcpy(v.data()+n+4,p.data(),p.size());}
static void abi(V &v,unsigned at){const uint32_t a[]={0x01000000,53,0x5f414351,0x4c4d,0,0};for(unsigned i=0;i<6;++i)word(v,at+4*i,a[i]);}
// Fixed wire tags/field offsets independently transcribed from pinned Linux structures.
static V event(){V v(4),s(104),reg(36),map(128),mem;word(v,0,1);word(s,0,123);abi(s,4);word(s,36,2);word(s,72,4);word(s,76,64);word(map,4,1);word(map,124,8);
 for(unsigned i=0;i<4;++i){V r(16);word(r,0,10+i);word(r,4,5);word(r,8,i?1u<<(i-1):0);word(r,12,3);tlv(mem,34,r);}tlv(v,32,s);tlv(v,33,reg);tlv(v,16,map);tlv(v,18,mem);return v;}
static NabuHtc htc(){NabuHtc h;h.state=NabuHtc::Started;h.endpoints[1].service=0x300;h.endpoints[2].service=0x100;return h;}
static bool feed(NabuWmi &w,const V &v){return w.receive(v.data(),v.size());}
static NabuWmi started(){NabuWmi w;assert(w.begin(htc()));return w;}
static V ready(unsigned status){V v(4),r(36);word(v,0,2);abi(r,0);for(unsigned i=0;i<6;++i)r[24+i]=i+1;word(r,32,status);tlv(v,35,r);return v;}
int main(){auto v=event();NabuWmi w;NabuHtc h;assert(!w.begin(h));h=htc();h.endpoints[1]={};assert(!w.begin(h));assert(w.begin(htc()));assert(!feed(w,ready(0)));
 for(unsigned n=0;n<v.size();++n){auto t=started();assert(!t.receive(v.data(),n)&&t.phase==NabuWmi::WaitingService&&t.request_count==0);}
 auto bad=v;word(bad,12,0x02000000);assert(!feed(w,bad));bad=v;word(bad,80,17);assert(!feed(w,bad));assert(feed(w,v));assert(w.build==123&&w.chains==2&&w.max_scan_channels==64&&w.request_count==4);assert(w.service(4)&&w.service(127)&&!w.service(1)&&!w.service(128));
 NabuWmi::ResourceConfig cfg;cfg.words[0]=2;cfg.words[1]=8;assert(w.memory_bytes(0,cfg,4)==24&&w.memory_bytes(1,cfg,4)==24&&w.memory_bytes(2,cfg,4)==72&&w.memory_bytes(3,cfg,4)==40&&w.memory_bytes(3,cfg,0)==72&&w.memory_bytes(99,cfg,0)==0);
 NabuWmi::Chunk chunks[]={{10,0xa0000000,24},{11,0xa0001000,24},{12,0xa0002000,72},{13,0xa0003000,40}};
 assert(!w.prepare_init(cfg,4,chunks,3));chunks[3].id=99;assert(!w.prepare_init(cfg,4,chunks,4));chunks[3].id=13;chunks[3].bytes=39;assert(!w.prepare_init(cfg,4,chunks,4));chunks[3].bytes=40;assert(w.prepare_init(cfg,4,chunks,4)&&w.bytes==300);
 V expected(4),init(28),res(176),arr;word(expected,0,1);abi(init,0);word(init,24,4);word(res,0,2);word(res,4,8);tlv(expected,74,init);tlv(expected,75,res);for(auto c:chunks){V p(16);word(p,0,c.id);word(p,4,c.iova);word(p,8,c.bytes);tlv(arr,76,p);}tlv(expected,18,arr);assert(expected.size()==w.bytes&&!memcmp(expected.data(),w.request,w.bytes));assert(!feed(w,ready(0)));w.sent();assert(feed(w,ready(0))&&w.phase==NabuWmi::Ready&&w.mac[5]==6);w.invalidate();assert(!w.service(4)&&!feed(w,v)&&!feed(w,ready(0)));
 auto fail=started();assert(feed(fail,v)&&fail.prepare_init(cfg,4,chunks,4));fail.sent();assert(feed(fail,ready(7))&&fail.phase==NabuWmi::Failed&&fail.ready_status==7);
 // Zero firmware memory requests are valid and produce an empty chunk array.
 auto empty=v;word(empty,80,0);empty.resize(empty.size()-80);empty[empty.size()-4]=0;empty[empty.size()-3]=0;
 auto zero=started();assert(feed(zero,empty)&&zero.request_count==0&&zero.prepare_init(cfg,0,nullptr,0)&&zero.bytes==220);
 // One firmware request may be satisfied by multiple separately owned chunks.
 auto split=started();assert(feed(split,v));NabuWmi::Chunk pieces[]={{10,0xa0000000,8},{10,0xa0000010,16},{11,0xa0001000,24},{12,0xa0002000,72},{13,0xa0003000,40}};assert(split.prepare_init(cfg,4,pieces,5)&&split.bytes==320);
 auto timeout=started();for(unsigned i=0;i<5000;++i)timeout.tick();assert(timeout.phase==NabuWmi::Failed&&!feed(timeout,v));
 puts("WMI: source-derived SERVICE_READY/INIT/READY, all-prefix truncation, ABI rejection, four-bit service map, memory sizing and exact INIT bytes, endpoint gating, failure/loss/timeout passed");
}
'''

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    source=a.output/'wmi.cpp';source.write_text(HARNESS);binary=a.output/'wmi-test'
    subprocess.run(host_command(['clang++-18','-std=c++17','-fsanitize=address,undefined','-fno-omit-frame-pointer','-I'+host_path(ROOT/'patches/nabu-wireless'),host_path(source),'-o',host_path(binary)]),check=True)
    r=subprocess.run(host_command([host_path(binary)]),capture_output=True);(a.output/'test.log').write_bytes(r.stdout);(a.output/'test.stderr').write_bytes(r.stderr);r.check_returncode()
    report={'hardware_tested':False,'sanitizers':['address','undefined'],'result':r.stdout.decode().strip(),'source':'SeimoDev/linux-xiaomi-nabu@4e6d08bb1b467c721e19cd693e4ec7388d982d73 ath10k wmi-tlv.[ch], wmi.[ch], core.c WCN3990'}
    (a.output/'report.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))
if __name__=='__main__':main()
