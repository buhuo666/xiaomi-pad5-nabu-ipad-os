#!/usr/bin/env python3
"""Check bounded SUID updates using original Android payloads and synthetic timing."""
import argparse
import json
from pathlib import Path
import struct
import subprocess

from check_darwinboot_8796 import host_command, host_path
from check_nabu_ssc_census import registered_lookup_fixture

ROOT = Path(__file__).resolve().parents[1]


def varint(value):
    data = bytearray()
    while value >= 128:
        data.append((value & 127) | 128)
        value >>= 7
    return bytes(data) + bytes([value])


def message(field, data):
    return varint(field << 3 | 2) + varint(len(data)) + data


def fixed(field, value, width):
    return varint(field << 3 | (1 if width == 8 else 5)) + value.to_bytes(width, 'little')


def event_packet(row, client, payload=None):
    uid = row['suid']
    sender = fixed(1, int(uid[16:], 16), 8) + fixed(2, int(uid[:16], 16), 8)
    body = fixed(1, row['msg_id'], 4) + fixed(2, row['ticks'], 8)
    body += message(3, bytes.fromhex(row['payload']) if payload is None else payload)
    protobuf = message(1, sender) + message(2, body)
    tlvs = b'\x01\x08\x00' + client.to_bytes(8, 'little')
    tlvs += b'\x02' + struct.pack('<HH', len(protobuf) + 2, len(protobuf)) + protobuf
    return b'\x04\x00\x00\x22\x00' + struct.pack('<H', len(tlvs)) + tlvs


def fixtures(rows):
    result = {}
    ack = bytes.fromhex(next(row['hex'] for row in rows if row['kind'] == 'rx' and
                            row.get('node') == 9 and row['hex'].startswith('02')))
    client = None
    at = 7
    while at < len(ack):
        kind, size = ack[at], int.from_bytes(ack[at + 1:at + 3], 'little')
        if kind == 0x10:
            assert size == 8
            client = int.from_bytes(ack[at + 3:at + 3 + size], 'little')
        at += 3 + size
    assert client is not None
    result['ack'] = ack
    lookups = [bytes.fromhex(row['hex']) for row in rows if row['kind'] == 'tx'][:7]
    types = ['accel', 'gyro', 'mag', 'ambient_light', 'pressure', 'proximity', 'ambient_light_back']
    for i, name in enumerate(types):
        result[f'lookup_{i}'] = registered_lookup_fixture(lookups[i])
        suid = next(row for row in rows if row['kind'] == 'event' and row['msg_id'] == 768 and
                    row['suid'] == 'ab' * 16 and bytes.fromhex(row['payload']).startswith(message(1, name.encode())))
        result[f'empty_{i}'] = event_packet(suid, client, message(1, name.encode()))
        result[f'suid_{i}'] = event_packet(suid, client)
        if i == 0:
            # A subsequent list change includes another candidate. The initial
            # nonempty set is frozen for this run; this is not a hotplug test.
            extra = fixed(1, 0x1717171717171717, 8) + fixed(2, 0x1818181818181818, 8)
            result['changed_0'] = event_packet(suid, client, bytes.fromhex(suid['payload']) + message(2, extra))
        if i < 4:
            physical = next(row['ids'][0] for row in rows if row['kind'] == 'suids' and row['type'] == name)
            for label, number in [('attr', 128), ('sample', 1025)]:
                event = next(row for row in rows if row['kind'] == 'event' and row['suid'] == physical and row['msg_id'] == number)
                result[f'{label}_{i}'] = event_packet(event, client)
                if label == 'attr' and i == 0:
                    # Keep only the first complete attribute field from the
                    # real packet, producing valid but incomplete metadata.
                    payload = bytes.fromhex(event['payload'])
                    assert payload[0] == 0x0a
                    at, size, shift = 1, 0, 0
                    while True:
                        byte = payload[at]
                        at += 1
                        size |= (byte & 127) << shift
                        if byte < 128:
                            break
                        shift += 7
                    result['incomplete_attr_0'] = event_packet(event, client, payload[:at + size])
    return result


HARNESS = r'''
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <memory>
#include <string>
#include <vector>
#include "NabuSscCensus.h"
#include "fixtures.h"
using Bytes=std::vector<uint8_t>;
using NabuSsc::State;
static Bytes unhex(const char *text){
    std::string s(text);Bytes b;
    for(size_t i=0;i<s.size();i+=2)b.push_back(uint8_t(std::stoul(s.substr(i,2),nullptr,16)));
    return b;
}
struct IO {
    std::vector<Bytes> sent;unsigned events=0;
    bool send_ssc(uint32_t node,uint32_t port,uint32_t from,const uint8_t *p,uint32_t size){
        assert(node==9&&port==12&&from==0x100);sent.emplace_back(p,p+size);return true;
    }
    void ssc_event(unsigned,NabuSsc::Suid,uint32_t,uint64_t,NabuSsc::Span){++events;}
};
struct Case {
    IO io;NabuSsc::Census<IO> census{io};size_t acknowledged=0;
    void feed(const Bytes &b,uint64_t now){census.receive(9,12,0x100,b.data(),unsigned(b.size()),now);}
    void event(const char *hex,uint64_t now){feed(unhex(hex),now);}
    void acknowledge(uint64_t now){
        while(acknowledged<io.sent.size()){
            Bytes b=unhex(ack);const auto &request=io.sent[acknowledged++];
            b[1]=request[1];b[2]=request[2];feed(b,now);
        }
    }
    void start(){
        census.start(9,12,100);census.tick(100);assert(io.sent.size()==7);acknowledge(100);
        const char *wanted[]={lookup_0,lookup_1,lookup_2,lookup_3,lookup_4,lookup_5,lookup_6};
        for(unsigned i=0;i<7;++i){
            assert(io.sent[i]==unhex(wanted[i]));assert(census.discovery[i].deadline_ms==3100);
        }
    }
    void ready(const char *suid,const char *attr,const char *sample,uint64_t now){
        const auto before=io.sent.size();event(suid,now);census.tick(now);
        assert(io.sent.size()==before+1); // One attribute request for the real SUID.
        acknowledge(now+1);event(attr,now+2);census.tick(now+2);
        assert(io.sent.size()==before+2); // Exactly one subscription.
        acknowledge(now+3);event(sample,now+4);
    }
    Bytes discoveries()const{
        const auto *p=reinterpret_cast<const uint8_t *>(census.discovery);
        return Bytes(p,p+sizeof census.discovery);
    }
};
int main(){
    {auto c=std::make_unique<Case>();c->start();
        for(const char *e:{empty_0,empty_1,empty_2,empty_4,empty_5,empty_6})c->event(e,101);
        c->ready(suid_3,attr_3,sample_3,110); // ALS never waits for absent pressure/proximity.
        assert(c->census.stream_count==1&&c->census.streams[0].samples==1);
        c->ready(suid_0,attr_0,sample_0,1500);
        c->ready(suid_1,attr_1,sample_1,2300);
        c->ready(suid_2,attr_2,sample_2,3000);
        assert(c->census.stream_count==4);
        const auto sent=c->io.sent.size();assert(sent==15);
        for(unsigned i=0;i<20;++i){
            c->event(empty_0,3030+i);c->event(changed_0,3030+i);
            c->event(suid_0,3030+i);c->event(attr_0,3030+i);c->census.tick(3030+i);
        }
        assert(c->io.sent.size()==sent&&c->census.discovery[0].count==1&&c->census.stream_count==4);
        c->census.tick(3099);assert(c->census.discovery[4].state==State::Lookup);
        c->census.tick(3100);
        for(unsigned i=0;i<4;++i)assert(c->census.discovery[i].state==State::Ready&&c->census.streams[i].samples==1);
        for(unsigned i=4;i<7;++i)assert(c->census.discovery[i].state==State::Absent);
        c->census.tick(8099);assert(!c->census.result.stopping);
        c->event(sample_0,8100); // Receive enforces the 8-second cap before tick.
        assert(c->census.result.stopping);
        for(unsigned i=0;i<4;++i)assert(c->census.streams[i].samples==1);
        c->census.tick(8100);assert(c->io.sent.size()==sent+4&&!c->census.result.done);
        c->acknowledge(8101);c->census.tick(8101);assert(c->census.result.done);
        for(unsigned i=0;i<4;++i)assert(c->census.streams[i].disabled);
        puts("PASS: four real payload streams after synthetic initial-empty, independent ALS, frozen candidates, one subscription, 8-second receive cap and disable ACK drain");
    }
    {auto c=std::make_unique<Case>();c->start();
        for(const char *e:{empty_0,empty_1,empty_2,empty_3,empty_4,empty_5,empty_6})c->event(e,101);
        c->census.tick(3099);assert(!c->census.result.done&&c->io.sent.size()==7);
        c->census.tick(3100);assert(c->census.result.done&&c->io.sent.size()==7);
        for(const auto &d:c->census.discovery)assert(d.state==State::Absent);
        const auto before=c->discoveries();c->event(suid_0,3101);assert(c->discoveries()==before);
        puts("PASS: persistent empty lists become Absent at the original deadline without reissuing lookups");
    }
    {auto c=std::make_unique<Case>();c->start();c->census.tick(3100);
        assert(c->census.result.done);for(const auto &d:c->census.discovery)assert(d.state==State::Timeout);
        puts("PASS: no SUID event becomes Timeout");
    }
    {auto c=std::make_unique<Case>();c->start();c->event(suid_0,3100);
        assert(c->census.discovery[0].state==State::Timeout&&c->census.discovery[0].count==0);
        c->census.tick(3100);assert(c->census.result.done&&c->io.sent.size()==7);
        puts("PASS: first SUID at the exact deadline is refused before tick");
    }
    {auto c=std::make_unique<Case>();c->start();c->event(empty_0,101);c->event(suid_0,3100);
        assert(c->census.discovery[0].state==State::Absent&&c->census.discovery[0].count==0);
        assert(c->io.sent.size()==7);
        puts("PASS: nonempty update at deadline cannot revive an initially empty type");
    }
    {auto c=std::make_unique<Case>();c->start();c->event(suid_0,3099);c->census.tick(3099);
        assert(c->io.sent.size()==8);c->acknowledge(3099);c->event(attr_0,3100);
        const auto &candidate=c->census.discovery[0].candidates[0];
        assert(candidate.state==State::Timeout&&candidate.attributes.present==0&&c->census.stream_count==0);
        c->census.tick(3100);assert(c->census.result.done&&c->io.sent.size()==8);
        puts("PASS: attributes at deadline cannot populate or subscribe a timed-out candidate");
    }
    {auto c=std::make_unique<Case>();c->start();c->ready(suid_0,attr_0,sample_0,3097);
        assert(c->census.discovery[0].state==State::Ready&&c->census.stream_count==1);
        assert(c->census.streams[0].configured&&c->census.streams[0].samples==1);
        puts("PASS: attributes one millisecond before deadline configure and deliver real samples");
    }
    {auto c=std::make_unique<Case>();c->start();c->ready(suid_3,attr_3,sample_3,110);
        c->event(suid_0,150);c->census.tick(150);c->acknowledge(151);c->event(incomplete_attr_0,152);
        assert(c->census.discovery[0].state==State::Incomplete);
        const auto sent=c->io.sent.size();c->event(attr_0,3100);c->census.tick(3100);
        assert(c->census.discovery[0].state==State::Incomplete&&c->census.stream_count==1&&c->io.sent.size()==sent);
        puts("PASS: incomplete metadata cannot be completed outside the shared discovery window");
    }
    {auto c=std::make_unique<Case>();c->start();c->ready(suid_3,attr_3,sample_3,110);
        c->census.finish(200);const auto before=c->discoveries();const auto events=c->io.events;
        c->event(suid_0,201);c->event(attr_0,201);c->event(attr_3,202);c->event(sample_3,203);
        assert(c->discoveries()==before&&c->census.stream_count==1&&c->census.streams[0].samples==1&&c->io.events==events);
        c->census.tick(204);assert(c->io.sent.size()==10&&!c->census.result.done);
        c->acknowledge(205);c->census.tick(205);assert(c->census.result.done&&c->census.streams[0].disabled);
        c->event(sample_3,206);assert(c->census.streams[0].samples==1&&c->discoveries()==before);
        puts("PASS: stop freezes late discovery, attributes and samples while accepting disable ACKs");
    }
    {auto c=std::make_unique<Case>();c->start();c->event(suid_0,150);c->census.tick(150);
        c->acknowledge(151);c->census.finish(200);const auto before=c->discoveries();
        c->event(attr_0,201);c->census.tick(202);
        assert(c->census.result.done&&c->discoveries()==before&&c->census.stream_count==0&&c->io.sent.size()==8);
        puts("PASS: stop during pending attributes cannot create a subscription");
    }
    puts("PASS: 10 bounded discovery scenarios");
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--capture', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    rows = [json.loads(line) for line in args.capture.read_text().splitlines()]
    (args.output / 'fixtures.h').write_text('\n'.join(
        f'static const char *{name}="{data.hex()}";' for name, data in fixtures(rows).items()) + '\n', newline='\n')
    source = args.output / 'ssc-discovery.cpp'
    source.write_text(HARNESS, newline='\n')
    binary = args.output / 'ssc-discovery'
    command = host_command(['clang++-18', '-std=c++17', '-Wall', '-Wextra', '-Werror',
        '-Wno-unused-variable', '-Wno-misleading-indentation', '-fsanitize=address,undefined',
        '-fno-omit-frame-pointer', '-g', '-I' + host_path(ROOT / 'patches/nabu-sensors'),
        '-I' + host_path(args.output), host_path(source), '-o', host_path(binary)])
    result = subprocess.run(command, capture_output=True)
    (args.output / 'compile.log').write_bytes(result.stdout + result.stderr)
    result.check_returncode()
    result = subprocess.run(host_command([host_path(binary)]), capture_output=True, timeout=30)
    (args.output / 'run.log').write_bytes(result.stdout + result.stderr)
    report = {'passed': result.returncode == 0, 'device_tested': False, 'source_capture': str(args.capture),
              'startup_window_ms': 3000, 'mode3_sampling_limit_ms': 8000, 'scenarios': 10,
              'scope': 'First nonempty SUID set within bounded startup; no later membership reconciliation',
              'fixtures': 'Original Android payloads with synthetic arrival timing, initial empty lists, membership change and incomplete metadata',
              'wire_change': 'Only lookup register_updates field 2 false to true; one lookup per type',
              'limitation': 'Delayed registration is a hypothesis, not confirmed device evidence',
              'sanitizers': ['address', 'undefined'], 'command': command,
              'stdout': result.stdout.decode(errors='replace')}
    (args.output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(report['stdout'])
    result.check_returncode()


if __name__ == '__main__':
    main()
