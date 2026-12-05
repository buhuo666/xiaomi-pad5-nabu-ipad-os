#!/usr/bin/env python3
"""Run the actual SLPI pending-ALS receive/flush methods with controlled clocks."""
import argparse
import json
from pathlib import Path
import subprocess

from check_darwinboot_8796 import host_command, host_path

ROOT = Path(__file__).resolve().parents[1]


def block(source, marker):
    start = source.index(marker)
    opening = source.index('{', start)
    depth = 1
    end = opening + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]


PRELUDE = r'''
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <memory>
#include <vector>
#include "NabuSscNative.h"
#include "NabuSscClock.h"
static uint32_t slpi_clock_epoch=1;
static constexpr int kIOReturnAborted=-1;
static void log(const char *,...){}
struct Trial {
    NabuSsc::Census<Trial> census{*this};
    NabuSsc::Native<Trial> native{*this};
    NabuSsc::ClockMapping native_clock{};
    NabuSsc::ClockQualification native_clock_qualification{};
    NabuSsc::ClockCursor native_cursors[NabuSensorKindCount]{};
    uint64_t native_now_ms=0;
    unsigned native_clock_rejected=0;
    std::vector<NabuSensorRecord> received;
    std::vector<uint32_t> invalidated;
    static NabuSsc::ClockBracket next_bracket;
    static NabuSsc::ClockBracket clock_bracket(){return next_bracket;}
    uint64_t native_timeout_ms(unsigned)const{return 2000;}
    int32_t native_submit(const NabuSensorDescription &,const NabuSensorRecord &r){received.push_back(r);return 0;}
    void native_invalidate(unsigned kind,int32_t){invalidated.push_back(kind);}
'''

TEST = r'''
};
NabuSsc::ClockBracket Trial::next_bracket{};
using namespace NabuSsc;
static constexpr uint64_t InitialVirtual=3000000;
static const Suid accel_id{1,2},als_id{3,4};
static ClockBracket bracket(uint64_t step){
    return {2000000+step,4000000+step,InitialVirtual+step,ClockFrequency,2000000+step};
}
static std::unique_ptr<Trial> fixture(){
    auto t=std::make_unique<Trial>();
    assert(t->native_clock.observe(bracket(0),ClockFrequency/1000)==ClockUpdate::Initial);
    ClockQualificationPolicy policy{1,4,ClockFrequency/10,ClockFrequency,ClockFrequency/2};
    assert(t->native_clock_qualification.arm(t->native_clock,ClockEpoch::Virtual,policy));
    for(unsigned kind:{unsigned(NabuSensorAccelerometer),unsigned(NabuSensorAmbientLight)}){
        auto &d=t->census.discovery[kind];d.count=1;
        auto &c=d.candidates[0];c.suid=kind==0?accel_id:als_id;c.state=State::Ready;
        strcpy(c.attributes.name,kind==0?"LSM6DSO":"TCS3701");strcpy(c.attributes.vendor,"original");
        c.attributes.stream_type=kind==0?0:1;
        auto &s=t->census.streams[t->census.stream_count++];s.type=kind;s.suid=c.suid;
        s.sent=s.configured=true;
    }
    return t;
}
static void early_als(Trial &t,uint64_t ticks=InitialVirtual+9000){
    Sample s{};s.count=1;s.status=3;s.has_status=true;
    const uint32_t lux=0x41840000;memcpy(&s.values[0],&lux,4); // Original 16.5 lux bits.
    Trial::next_bracket=bracket(10000);t.native_now_ms=1;
    Trial::receive_native(&t,NabuSensorAmbientLight,als_id,ticks,s);
    assert(t.received.empty());
}
static void qualify(Trial &t){
    Sample s{};s.count=3;s.status=3;s.has_status=true;
    for(unsigned i=1;i<=4;++i){
        Trial::next_bracket=bracket(800000*i);t.native_now_ms=42*i;
        Trial::receive_native(&t,NabuSensorAccelerometer,accel_id,InitialVirtual+800000*i-1000,s);
    }
    assert(t.native_clock_qualification.qualified(t.native_clock));
}
static unsigned als_count(const Trial &t){unsigned n=0;for(const auto &r:t.received)n+=r.kind==NabuSensorAmbientLight;return n;}
static ClockBracket resumed(uint64_t step,uint64_t mach_base=6000000){
    return {mach_base+step,12000000+step,11000000+step,ClockFrequency,mach_base+step};
}
static void accel(Trial &t,const ClockBracket &b,uint64_t ticks,uint64_t now_ms){
    Sample s{};s.count=3;s.status=3;s.has_status=true;
    Trial::next_bracket=b;t.native_now_ms=now_ms;
    Trial::receive_native(&t,NabuSensorAccelerometer,accel_id,ticks,s);
}
static void clock_generation_recovery(){
    {auto t=fixture();early_als(*t);qualify(*t);const size_t before=t->received.size();
        const uint64_t last_mach=t->native_cursors[0].mach_ticks;
        const uint64_t old_ticks=t->native_cursors[0].ssc_ticks;
        assert(t->native.active(0)&&t->native.active(3));
        // An offset jump retires the two published sources before the old batch
        // is examined. Its old ticks cannot qualify the newly observed segment.
        accel(*t,resumed(0),old_ticks,400);
        assert(t->native_clock.generation()==2&&t->native_clock_qualification.generation()==2);
        assert(!t->native.active(0)&&!t->native.active(3)&&t->invalidated.size()==2);
        assert(!t->native_pending_als.valid&&!t->native_clock.valid());
        assert(t->native_clock_qualification.samples(0)==0&&t->received.size()==before);
        assert(t->native_cursors[0].mach_ticks==last_mach);
        accel(*t,resumed(800000),11800001,442); // Future at this current bracket.
        assert(t->received.size()==before&&t->native_clock_qualification.samples(0)==0);
        accel(*t,resumed(ClockFrequency+1000000),11001000,1452); // Old within new segment, but >1s age.
        assert(t->received.size()==before&&t->native_clock_qualification.samples(0)==0);
        const uint64_t base=ClockFrequency+2000000;
        Sample light{};light.count=1;light.status=3;light.has_status=true;
        const uint32_t lux=0x42480000;memcpy(&light.values[0],&lux,4);
        Trial::next_bracket=resumed(base);t->native_now_ms=400+base/19200;
        const uint64_t light_ticks=Trial::next_bracket.virtual_ticks-1000;
        const uint64_t light_mach=Trial::next_bracket.mach_before-1000;
        Trial::receive_native(t.get(),NabuSensorAmbientLight,als_id,light_ticks,light);
        assert(t->native_pending_als.valid&&t->received.size()==before);
        for(unsigned i=1;i<=4;++i){
            const uint64_t step=base+800000*i;const auto b=resumed(step);
            accel(*t,b,b.virtual_ticks-1000,400+step/19200);
            assert(t->native_clock_qualification.samples(0)==i);
            assert(!t->native_clock_qualification.rearm_generation(t->native_clock));
            assert(t->native_clock_qualification.samples(0)==i);
            assert(t->received.size()==before+(i==4?2:0));
        }
        assert(t->native_clock.epoch()==ClockEpoch::Virtual&&t->native.active(0)&&t->native.active(3));
        assert(t->received[before].ssc_ticks==light_ticks&&t->received[before].mach_timestamp==light_mach);
        assert(t->received[before].value_bits[0]==lux&&t->native_cursors[0].mach_ticks>last_mach);
        accel(*t,resumed(base+4000000),old_ticks,1800);
        assert(t->received.size()==before+2); // Old batches remain rejected after requalification.
    }
    // Clock qualification alone does not waive the last published Mach time.
    {auto t=fixture();qualify(*t);const size_t before=t->received.size();
        const uint64_t last_mach=t->native_cursors[0].mach_ticks;
        accel(*t,resumed(0,1000000),10999000,400);
        for(unsigned i=1;i<=4;++i){const auto b=resumed(800000*i,1000000);
            accel(*t,b,b.virtual_ticks-1000,400+42*i);}
        assert(t->native_clock.valid()&&!t->native.active(0)&&t->received.size()==before);
        assert(t->native_cursors[0].mach_ticks==last_mach);
        const auto later=resumed(5000000,1000000);accel(*t,later,later.virtual_ticks-1000,700);
        assert(t->native.active(0)&&t->received.size()==before+1);
        assert(t->received.back().mach_timestamp==5999000&&t->received.back().mach_timestamp>last_mach);
    }
    // A bad bracket invalidates now; a later good read in that same new
    // generation must be able to rearm without needing another offset jump.
    {auto t=fixture();qualify(*t);const size_t before=t->received.size();
        auto bad=resumed(0);bad.frequency=24000000;accel(*t,bad,bad.virtual_ticks-1000,400);
        assert(!t->native.active(0)&&!t->native_clock.observation_ready());
        assert(t->native_clock_qualification.retired()&&t->received.size()==before);
        const uint64_t generation=t->native_clock.generation();
        const auto fresh=resumed(100000);accel(*t,fresh,fresh.virtual_ticks-1000,410);
        assert(t->native_clock.generation()==generation&&!t->native_clock_qualification.retired());
        assert(t->native_clock_qualification.generation()==generation&&t->received.size()==before);
        for(unsigned i=1;i<=4;++i){const auto b=resumed(100000+800000*i);
            accel(*t,b,b.virtual_ticks-1000,410+42*i);}
        assert(t->native.active(0)&&t->received.size()==before+1&&t->invalidated.size()==1);
    }
    puts("PASS: production generation changes withdraw sources, reject old/future/aged data, requalify fixed domain with four fresh samples, retain monotonic Mach cursors and recover after deferred valid bracket");
}
int main(){
    {auto t=fixture();early_als(*t);assert(t->native_pending_als.valid);qualify(*t);
        assert(als_count(*t)==1&&t->native.active(NabuSensorAmbientLight));
        const auto &r=t->received.front();assert(r.kind==NabuSensorAmbientLight);
        assert(r.ssc_ticks==InitialVirtual+9000&&r.mach_timestamp==2009000);
        assert(r.value_bits[0]==0x41840000&&r.accuracy==3);
        assert(r.mach_timestamp!=Trial::next_bracket.mach_after&&!t->native_pending_als.valid);
        t->native_flush_pending_als();assert(als_count(*t)==1);
    }
    // A real light change before qualification replaces the pending value,
    // retaining that newer acquisition timestamp rather than a synthetic retry.
    {auto t=fixture();early_als(*t);Sample changed{};changed.count=1;changed.status=3;
        const uint32_t lux=0x42c80000;memcpy(&changed.values[0],&lux,4);
        Trial::next_bracket=bracket(40000);t->native_now_ms=2;
        Trial::receive_native(t.get(),NabuSensorAmbientLight,als_id,InitialVirtual+39000,changed);
        qualify(*t);assert(als_count(*t)==1);
        const auto &r=t->received.front();assert(r.ssc_ticks==InitialVirtual+39000&&r.mach_timestamp==2039000);
        assert(r.value_bits[0]==lux);
    }
    {auto t=fixture();early_als(*t);t->native_clock.invalidate();t->native_flush_pending_als();
        assert(!t->native_pending_als.valid&&als_count(*t)==0);
    }
    {auto t=fixture();early_als(*t);t->census.streams[1].disabled=true;t->native_flush_pending_als();
        assert(!t->native_pending_als.valid);qualify(*t);assert(als_count(*t)==0);
    }
    {auto t=fixture();early_als(*t);t->census.discovery[3].candidates[0].state=State::Unavailable;
        t->native_flush_pending_als();assert(!t->native_pending_als.valid&&als_count(*t)==0);
    }
    {auto t=fixture();early_als(*t);t->native_now_ms=2002;t->native_flush_pending_als();
        assert(!t->native_pending_als.valid&&als_count(*t)==0);
    }
    {auto t=fixture();early_als(*t,InitialVirtual-1);qualify(*t);assert(als_count(*t)==0);}
    // A sample from the future at receipt must not become legitimate merely
    // because qualification takes long enough for the counter to catch up.
    {auto t=fixture();early_als(*t,InitialVirtual+20000);qualify(*t);assert(als_count(*t)==0);}
    {auto t=fixture();t->census.discovery[3].candidates[0].attributes.stream_type=0;early_als(*t);
        assert(!t->native_pending_als.valid);qualify(*t);assert(als_count(*t)==0);
    }
    {auto t=fixture();early_als(*t);t->census.result.stopping=true;t->native_flush_pending_als();
        assert(!t->native_pending_als.valid&&als_count(*t)==0);
    }
    clock_generation_recovery();
    puts("PASS: production receive/flush retains real early ALS bits/SUID/ticks, releases once at original mapped time, rejects generation/source/stop/age failures and future-at-receipt samples");
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    source = (ROOT / 'patches/nabu-sensors/NabuSlpi.cpp').read_text()
    pending = block(source, 'struct NativePendingAls') + ' native_pending_als;\n'
    methods = '\n'.join(block(source, marker) for marker in (
        'bool native_als_source_ready(', 'void native_flush_pending_als(', 'static void receive_native('))
    generated = args.output / 'pending-als.cpp'
    generated.write_text(PRELUDE + pending + methods + TEST, newline='\n')
    binary = args.output / 'pending-als'
    command = host_command(['clang++-18', '-std=c++17', '-Wall', '-Wextra', '-Werror',
        '-Wno-misleading-indentation', '-fsanitize=address,undefined', '-fno-omit-frame-pointer', '-g',
        '-I' + host_path(ROOT / 'patches/nabu-sensors'), host_path(generated.resolve()),
        '-o', host_path(binary.resolve())])
    result = subprocess.run(command, capture_output=True)
    (args.output / 'compile.log').write_bytes(result.stdout + result.stderr)
    result.check_returncode()
    result = subprocess.run(host_command([host_path(binary.resolve())]), capture_output=True, timeout=30)
    (args.output / 'run.log').write_bytes(result.stdout + result.stderr)
    report = {'passed': result.returncode == 0, 'device_tested': False,
              'production_methods_extracted': True, 'sanitizers': ['address', 'undefined'],
              'command': command, 'stdout': result.stdout.decode(errors='replace')}
    (args.output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(report['stdout'])
    result.check_returncode()


if __name__ == '__main__':
    main()
