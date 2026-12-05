#!/usr/bin/env python3
"""Check the actual opt-in AES key router and ADT inclusion, without real keys."""
import argparse
import json
from pathlib import Path
import re
import subprocess

from check_darwinboot_8796 import host_command, host_path
from make_nabu_adt import make_tree, parse

ROOT=Path(__file__).resolve().parents[1]


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--output',type=Path,required=True)
    a=ap.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    abi=(ROOT/'src/NativeAES/OriginalAESABI.h').read_text()
    structure=re.search(r'struct IOAESKeyData \{.*?\n\};',abi,re.S)[0]
    header=host_path(ROOT/'patches/nabu-apfs/NabuAESLocalKey.h')
    source=a.output/'router-test.cpp'
    source.write_text('#include <cstdint>\n#include <cstring>\n#include <cassert>\n#include <cstdio>\n'+structure+
        '\n#include "'+header+'"\n'+r'''
int main(){
 unsigned char nonce[16],local[16];
 for(unsigned i=0;i<16;++i){nonce[i]=i;local[i]=0xa0+i;}
 unsigned cases=0;
 for(bool enabled:{false,true})for(unsigned selector:{0u,2000u,2201u,2202u,2212u})for(unsigned bits:{0u,128u,192u,256u}){
  IOAESKeyData key;memset(&key,0x5a,sizeof(key));key.selector=selector;key.bits=bits;
  IOAESKeyData before=key,software;memset(&software,0xcd,sizeof(software));
  IOAESKeyData *result=nabu_aes_local_key(&key,nonce,local,enabled,software);
  bool expected=bits==128&&(selector==2212||(selector==2201&&enabled));
  assert(!memcmp(&key,&before,sizeof(key)));
  if(expected){
   assert(result==&software&&result->selector==0&&result->bits==128);
   assert(!memcmp(result->bytes,selector==2212?nonce:local,16));
   assert(!memcmp(result->bytes+16,before.bytes+16,16));
  }else assert(result==&key);
  ++cases;
 }
 IOAESKeyData scratch{};assert(nabu_aes_local_key(nullptr,nonce,local,true,scratch)==nullptr);
 printf("PASS: %u routing combinations plus null input; original key unchanged\n",cases);
}
'''.replace('#include <initializer_list>',''),encoding='utf-8')
    # initializer_list is used only by this native host test, not kernel code.
    source.write_text('#include <initializer_list>\n'+source.read_text(),encoding='utf-8')
    binary=a.output/'router-test'
    subprocess.run(host_command(['clang++-18','-std=c++17','-Wall','-Wextra','-Werror',
        '-fsanitize=address,undefined',host_path(source),'-o',host_path(binary)]),check=True)
    result=subprocess.run(host_command([host_path(binary)]),capture_output=True)
    (a.output/'router-test.stdout').write_bytes(result.stdout)
    (a.output/'router-test.stderr').write_bytes(result.stderr);result.check_returncode()
    seed=bytes(range(64));nonce=bytes(range(16));local=bytes(range(16,32))
    def chosen(**kwargs):
        tree=parse(make_tree(seed,**kwargs).encode())
        return next(p for p,_ in tree[1] if p['name']==b'chosen\0')
    assert 'nabu-fairplay-local-key' not in chosen(image4_nonce_key=nonce)
    both=chosen(image4_nonce_key=nonce,fairplay_local_key=local)
    assert both['nabu-image4-nonce-key']==nonce and both['nabu-fairplay-local-key']==local
    for bad in [nonce,b'bad length']:
        try:chosen(image4_nonce_key=nonce,fairplay_local_key=bad)
        except ValueError:pass
        else:raise AssertionError('Invalid experiment key accepted')
    report=dict(status='passed',router_combinations=40,null_input=True,adt_checks=4,
        actual_abi_and_router=True,sanitizers=['address','undefined'],
        scope='Routing and opt-in only; NativeAES CBC implementation unchanged; no authorization result')
    (a.output/'host-check.json').write_text(json.dumps(report,indent=2)+'\n')
    print(result.stdout.decode().strip());print(json.dumps(report))


if __name__=='__main__':main()
