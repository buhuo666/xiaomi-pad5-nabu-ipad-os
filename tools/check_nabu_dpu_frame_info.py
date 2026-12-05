#!/usr/bin/env python3
"""Exercise the unintegrated FrameInfo core: real wire packing, ownership, witness and FIFO state."""
import argparse
import json
from pathlib import Path
import subprocess

from check_darwinboot_8796 import host_command, host_path

ROOT = Path(__file__).resolve().parents[1]
HARNESS = r'''
#include "NabuDpuFrameInfoCore.h"
#include <cassert>
#include <cstring>
#include <cstdio>
using namespace NabuDpuFrameInfo;
using TestCore=Core<3,8,8,4>;
static constexpr uint64_t Offset=UINT64_C(0x100000000);
static Arm arm(uint64_t sequence=1,uint32_t base=10,uint64_t time=100) {
    Arm x{};x.epoch=7;x.sequence=sequence;x.mapping=500+sequence;x.iova=0x10000+uint32_t(sequence)*0x1000;
    x.beforeFlush.frame[0]=x.afterFlush.frame[0]=base;
    x.beforeFlush.frame[1]=x.afterFlush.frame[1]=base+20;
    x.beginAbsolute=time;x.endAbsolute=time+10;x.stableReads=true;return x;
}
static Acceptance accepted(const Arm &x) {
    Acceptance a{};a.epoch=x.epoch;a.sequence=x.sequence;a.mapping=x.mapping;a.iova=x.iova;
    a.observed.frame[0]=x.afterFlush.frame[0]+1;a.observed.frame[1]=x.afterFlush.frame[1]+1;
    a.beginAbsolute=x.endAbsolute+10;a.endAbsolute=x.endAbsolute+30;
    a.flushClear=a.storageMatched=true;return a;
}
static Vblank event(const Arm &x,uint64_t master=1) {
    Vblank v{};v.epoch=x.epoch;v.masterSequence=master;v.irqSequence=master;
    v.observed=accepted(x).observed;v.irqAbsolute=x.endAbsolute+5;v.irqContinuous=v.irqAbsolute+Offset;
    v.readBeginAbsolute=v.irqAbsolute+1;v.readEndAbsolute=v.irqAbsolute+2;
    v.masterAdvance=1;v.masterPending=v.stableReads=true;return v;
}
static uint64_t open(TestCore &c) {uint64_t token=0;assert(c.open(&token)==Ok&&token);assert(c.configure(token,3)==Ok);return token;}
static Key queued(TestCore &c,uint64_t token,uint32_t id,uint64_t requested=200) {
    Key k;assert(c.begin(token,id,&k)==Ok);assert(c.admit(k,requested)==Ok);return k;
}
template<class T>static void armed(T &c,const Key &key,const Arm &x) {
    assert(c.markArmAttempt(key,x)==Ok);assert(c.sealArm(key,x)==Ok);
}
static void shown(TestCore &c,const Key &key,const Arm &x,uint64_t master=1) {
    armed(c,key,x);assert(c.observe(event(x,master))==Ok);assert(c.accept(key,accepted(x))==Ok);
    assert(c.inspect(key)->phase==Displayed&&c.inspect(key)->presentation==event(x,master).irqContinuous);
}
static Retirement retired(const Arm &x) {return {x.epoch,x.sequence,x.mapping,x.sequence+1,true};}
void wire_protocol() {
    char name[64];uint32_t total=0;
    assert(tag(0,name,64,&total)==Ok&&total==2&&strcmp(name,"Presentation_time")==0&&name[63]==0);
    assert(tag(1,name,64,&total)==Ok&&strcmp(name,"Requested_presentation")==0);
    assert(tag(2,name,64,&total)==Invalid&&total==2&&name[0]==0);
    assert(tag(0,name,63,&total)==Invalid);
    Wire w;const uint64_t p=UINT64_C(0x123456789abcdef0),r=UINT64_C(0xfedcba9876543210);
    assert(encode(3,99,p,r,&w)==Ok&&w.count==4&&w.args[0]==3&&w.args[1]==99&&w.args[2]==p&&w.args[3]==r);
    assert(encode(2,99,p,r,&w)==Ok&&w.count==3&&w.args[2]==r);
    assert(encode(1,99,p,0,&w)==Ok&&w.count==3&&w.args[2]==p);
    assert(encode(0,99,0,0,&w)==Ok&&!w.count);
    assert(encode(2,99,0,r,&w)==Invalid&&!w.count); // requested-only still waits for real display.
    assert(encode(4,99,p,r,&w)==Invalid&&encode(0x80000003,99,p,r,&w)==Invalid);
    uint8_t bytes[16]{};for(unsigned i=0;i<8;++i){bytes[i]=uint8_t(r>>(8*i));bytes[i+8]=0xa5;}
    uint64_t value=0;assert(requestedFromSwap(bytes,16,&value)==Ok&&value==r);
    assert(requestedFromSwap(bytes,7,&value)==Invalid);
    memset(bytes,0,8);assert(requestedFromSwap(bytes,16,&value)==Ok&&value==0);
}
void witness_boundaries() {
    const auto x=arm();const auto a=accepted(x);const auto v=event(x);
    assert(match(x,a,v)==Matched);
    auto changed=x;changed.beforeFlush.frame[0]--;assert(match(changed,a,v)==CommitCrossedFrame);
    auto skipped=a;skipped.observed.frame[0]++;assert(match(x,skipped,v)==AcceptanceSkippedFrame);
    auto slave=v;slave.observed.frame[1]++;assert(match(x,a,slave)==CounterMismatch);
    auto gap=v;gap.gap=true;assert(match(x,a,gap)==EventGap);
    auto delayed=v;delayed.readEndAbsolute=a.endAbsolute+1;assert(match(x,a,delayed)==TimeMismatch);
    auto epoch=v;epoch.epoch++;assert(match(x,a,epoch)==WrongEpoch);
    auto missing=v;missing.masterPending=false;assert(match(x,a,missing)==UnstableObservation);
    auto fake=a;fake.flushClear=false;assert(match(x,fake,v)==AcceptanceMismatch);
    fake=a;fake.mapping++;assert(match(x,fake,v)==AcceptanceMismatch);
    auto wrapped=arm(1,UINT32_MAX);assert(accepted(wrapped).observed.frame[0]==0);
    assert(match(wrapped,accepted(wrapped),event(wrapped))==Matched);
}
void missing_and_late_witness() {
    TestCore c;auto token=open(c);auto k=queued(c,token,1);auto x=arm();
    armed(c,k,x);assert(c.accept(k,accepted(x))==Ok);
    Ticket ticket;assert(c.claim(token,&ticket)==Busy&&c.inspect(k)->presentation==0);
    // The frozen IRQ tuple arrives late to this worker, retaining its original time.
    assert(c.observe(event(x))==Ok&&c.inspect(k)->witness==Matched);
    assert(c.claim(token,&ticket)==Ok&&ticket.wire.args[2]==event(x).irqContinuous);
    assert(ticket.wire.args[2]!=accepted(x).endAbsolute+Offset);
    assert(c.finishSend(ticket,true)==Ok&&c.claim(token,&ticket)==NotFound);
    assert(c.observe(event(x))==Already&&c.accept(k,accepted(x))==Already);
    auto repeat=event(x,2);assert(c.observe(repeat)==ProtocolOrder); // same physical frame cannot become new.
    auto changed=event(x);changed.observed.frame[1]++;assert(c.observe(changed)==Invalid);
    // A second swap cannot reuse the first frame's witness, even after the
    // first has been safely retired and its transaction metadata reclaimed.
    assert(c.retire(k,retired(x))==Ok&&c.forget(k)==Ok);
    auto second=queued(c,token,2);auto sameFrame=arm(2);armed(c,second,sameFrame);
    assert(c.accept(second,accepted(sameFrame))==Ok);
    assert(c.inspect(second)->presentation==0&&c.inspect(second)->witness==WitnessAlreadyAssigned);
}
void fifo_retry_and_replacement() {
    TestCore c;auto token=open(c);auto one=queued(c,token,1),two=queued(c,token,2);
    auto x=arm(),y=arm(2,11,200);shown(c,one,x,1);shown(c,two,y,2);
    Ticket first,second;assert(c.claim(token,&first)==Ok&&first.key.swap==1);
    assert(c.claim(token,&second)==Busy);
    assert(c.finishSend(first,false)==Ok); // port queue full: exact first item remains head.
    assert(c.claim(token,&second)==Ok&&second.key.swap==1&&second.attempt!=first.attempt);
    assert(c.finishSend(first,true)==Stale);assert(c.finishSend(second,true)==Ok);
    assert(c.claim(token,&second)==Ok&&second.key.swap==2);
    uint64_t generation;assert(c.configure(token,3,&generation)==Ok); // port/callback changed.
    assert(c.finishSend(second,false)==Stale&&c.inspect(two)->feedback==Suppressed);
    assert(c.claim(token,&first)==NotFound);
    auto three=queued(c,token,3);auto z=arm(3,12,300);shown(c,three,z,3);
    assert(c.claim(token,&first)==Ok&&first.subscription==generation&&first.key.swap==3);
    assert(c.configure(token,0)==Ok&&c.finishSend(first,true)==Stale);
    assert(c.inspect(three)->feedback==Suppressed);
}
void close_orphans_and_resources() {
    TestCore c;auto token=open(c);Key noEnd;assert(c.begin(token,99,&noEnd)==Ok);
    auto key=queued(c,token,1);auto x=arm();armed(c,key,x);
    assert(c.close(token)==Ok&&c.cancelBegin(noEnd)==NotFound);
    auto old=c.inspect(key);assert(old->phase==Queued&&old->feedback==Orphaned&&!old->safeToRelease);
    assert(c.observe(event(x))==Ok&&c.accept(key,accepted(x))==Ok);
    assert(c.inspect(key)->phase==Displayed&&c.inspect(key)->feedback==Orphaned&&!c.inspect(key)->safeToRelease);
    Ticket t;assert(c.claim(token,&t)==Closed&&c.forget(key)==Busy);
    assert(c.retire(key,retired(x))==Ok&&c.inspect(key)->safeToRelease&&c.forget(key)==Ok);
    auto newToken=open(c);assert(newToken!=token&&c.admit(noEnd,0)==Closed);
    auto safe=queued(c,newToken,2);assert(c.fail(safe)==Ok&&c.inspect(safe)->safeToRelease&&c.forget(safe)==Ok);
    auto unsafe=queued(c,newToken,3);assert(c.markArmAttempt(unsafe,arm(2))==Ok);
    assert(c.accept(unsafe,accepted(arm(2)))==Invalid); // no post-write evidence yet.
    assert(c.fail(unsafe)==Ok); // failure during hardware programming, before seal.
    assert(c.inspect(unsafe)->phase==Failed&&!c.inspect(unsafe)->safeToRelease&&c.forget(unsafe)==Busy);
    auto closing=queued(c,newToken,4);auto next=arm(3,11,200);shown(c,closing,next,2);
    Ticket inFlight;assert(c.claim(newToken,&inFlight)==Ok);
    assert(c.close(newToken)==Ok&&c.finishSend(inFlight,true)==Stale);
    assert(c.inspect(closing)->phase==Displayed&&!c.inspect(closing)->safeToRelease);
}
void displayed_not_retired() {
    TestCore c;auto token=open(c);auto key=queued(c,token,1);auto x=arm();shown(c,key,x);
    Ticket t;assert(c.claim(token,&t)==Ok&&c.finishSend(t,true)==Ok);
    assert(c.inspect(key)->feedback==Sent&&c.inspect(key)->phase==Displayed&&!c.inspect(key)->safeToRelease);
    assert(c.forget(key)==Busy);
    auto bad=retired(x);bad.mapping++;assert(c.retire(key,bad)==Invalid);
    bad=retired(x);bad.replacementAccepted=false;assert(c.retire(key,bad)==Invalid);
    assert(c.retire(key,retired(x))==Ok&&c.forget(key)==Ok);
    auto next=queued(c,token,2);auto y=arm(2,11,200);armed(c,next,y);assert(c.accept(next,accepted(y))==Ok);
    assert(c.retire(next,retired(y))==Ok&&c.forget(next)==Busy); // notification still missing witness.
    assert(c.configure(token,0)==Ok&&c.forget(next)==Ok);
}
void ordering_and_capacity() {
    TestCore c;auto a=open(c),b=open(c);Key first,other;
    assert(c.begin(a,2,&first)==Ok&&c.begin(b,2,&other)==Busy);
    Key forged=first;forged.client=b;assert(c.admit(forged,0)==NotFound);
    assert(c.admit(first,0)==Ok&&c.admit(first,0)==Already);
    assert(c.begin(a,1,&other)==Ok&&c.admit(other,0)==ProtocolOrder&&c.cancelBegin(other)==Ok);
    assert(c.begin(a,UINT32_MAX,&other)==Ok&&c.admit(other,0)==Ok);
    Key wrapped;assert(c.begin(a,3,&wrapped)==Ok&&c.admit(wrapped,0)==ProtocolOrder);
    Core<1,1,1,1> tiny;uint64_t token;assert(tiny.open(&token)==Ok&&tiny.configure(token,3)==Ok);
    Key k1,k2;assert(tiny.begin(token,1,&k1)==Ok&&tiny.begin(token,2,&k2)==Busy);
    assert(tiny.admit(k1,0)==Ok&&tiny.begin(token,2,&k2)==Ok&&tiny.admit(k2,0)==Busy);
    assert(tiny.inspect(k1)->phase==Queued); // bounded storage never evicts active metadata.
    auto x=arm();armed(tiny,k1,x);assert(tiny.accept(k1,accepted(x))==Ok);
    auto stale=event(arm(2,11,200),2);assert(tiny.observe(stale)==Ok);
    assert(tiny.inspect(k1)->presentation==0); // a later frame is not a fallback timestamp.
    auto newer=event(arm(3,12,300),3);assert(tiny.observe(newer)==Ok&&tiny.historyOverwrites()==1);
    assert(tiny.inspect(k1)->presentation==0);
}
int main(){wire_protocol();witness_boundaries();missing_and_late_witness();fifo_retry_and_replacement();
 close_orphans_and_resources();displayed_not_retired();ordering_and_capacity();
 puts("FrameInfo core: seven protocol/witness/FIFO/ownership/lifecycle suites passed; no device semantics claimed");}
'''


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args(); out=args.output.resolve(); out.mkdir(parents=True, exist_ok=True)
    source=out/'frame-info.cpp'; source.write_text(HARNESS); binary=out/'frame-info'
    compile_command=['clang++','-std=c++17','-O1','-g','-Wall','-Wextra','-Werror',
                     '-fsanitize=address,undefined','-fno-omit-frame-pointer',
                     '-I'+host_path(ROOT/'patches/nabu-display'),host_path(source),'-o',host_path(binary)]
    for label,argv in [('compile',compile_command),('run',[host_path(binary)])]:
        r=subprocess.run(host_command(argv),capture_output=True,timeout=120)
        (out/(label+'.log')).write_bytes(r.stdout+r.stderr)
        if r.returncode: raise RuntimeError((r.stdout+r.stderr).decode(errors='replace')[-7000:])
    report=dict(passed=True,suites=7,production_core_header=True,sanitizers=['address','undefined'],
                wire_protocol=True,immutable_witness_and_counter_wrap=True,late_witness_and_repeat_same_frame=True,
                client_close_orphans=True,port_generation_and_fifo_retry=True,displayed_is_not_retired=True,
                integrated=False,capability_advertised=False,hardware_latch_semantics_verified=False,device_executed=False)
    (out/'report.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))


if __name__=='__main__':main()
