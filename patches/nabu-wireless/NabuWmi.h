// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include "NabuHtc.h"

// WCN399x WMI TLV protocol. Input/output includes the 4-byte WMI command/event
// header, not the outer HTC header. Resource/memory ownership belongs to caller.
struct NabuWmi {
    enum Phase { Dormant, WaitingService, ServiceReady, InitPrepared, WaitingReady, Ready, Failed, Lost } phase=Dormant;
    enum Tag { ArrayWords=16,ArrayStruct=18,Service=32,Regulatory=33,MemoryRequest=34,
        ReadyEvent=35,Init=74,Resources=75,MemoryChunk=76 };
    struct Requirement {uint32_t id=0,unit_size=0,flags=0,units=0;} requirements[16]{};
    struct Chunk {uint32_t id,iova,bytes;};
    // Exact 44-u32 wmi_tlv_resource_config order from the pinned header.
    // Caller must fill this from implemented host resources/capabilities; there
    // are no invented default peers, queues, WoW patterns or offload flags.
    struct ResourceConfig {uint32_t words[44]{};};
    uint32_t build=0,abi[6]{},regulatory[9]{},services[32]{},service_bytes=0;
    uint32_t phy=0,chains=0,ht_cap=0,vht_cap=0,sys_cap=0,max_scan_channels=0;
    uint32_t request_count=0,ready_status=0;
    uint8_t mac[6]{},request[864]{};
    unsigned bytes=0,elapsed=0;
    static uint32_t u32(const uint8_t *p){return NabuRmtfs::u32(p);}
    static void put32(uint8_t *p,uint32_t v){for(unsigned i=0;i<4;++i)p[i]=v>>(8*i);}
    static bool compatible(const uint8_t *p) {
        return u32(p)==0x01000000&&u32(p+8)==0x5f414351&&u32(p+12)==0x4c4d&&u32(p+16)==0&&u32(p+20)==0;
    }
    bool begin(const NabuHtc &htc) {
        if(phase!=Dormant||htc.state!=NabuHtc::Started||!htc.endpoint_for(0x100)||!htc.endpoint_for(0x300))return false;
        phase=WaitingService;elapsed=0;return true;
    }
    void invalidate(){phase=Lost;bytes=0;}
    void tick(){if((phase==WaitingService||phase==WaitingReady)&&++elapsed>=5000){phase=Failed;bytes=0;}}
    bool receive(const uint8_t *packet,unsigned size) {
        if(size<4||phase==Lost||phase==Failed)return false;
        unsigned event=u32(packet)&0xffffff;
        if(event==2&&phase==WaitingReady) {
            const uint8_t *ready=nullptr;
            for(unsigned at=4;at<size;) {
                if(size-at<4)return false;unsigned length=NabuRmtfs::u16(packet+at),tag=NabuRmtfs::u16(packet+at+2);
                if(length>size-at-4)return false;
                if(tag==ReadyEvent){if(ready||length<36)return false;ready=packet+at+4;}
                at+=4+length;
            }
            if(!ready||!compatible(ready))return false;
            ready_status=u32(ready+32);memcpy(mac,ready+24,6);
            phase=ready_status?Failed:Ready;return true;
        }
        if(event!=1||phase!=WaitingService)return false;
        const uint8_t *service=nullptr,*reg=nullptr,*map=nullptr,*mem=nullptr;
        unsigned map_bytes=0,mem_bytes=0;
        for(unsigned at=4;at<size;) {
            if(size-at<4)return false;unsigned length=NabuRmtfs::u16(packet+at),tag=NabuRmtfs::u16(packet+at+2);
            if(length>size-at-4)return false;const uint8_t *p=packet+at+4;
            if(tag==Service){if(service||length<104)return false;service=p;}
            if(tag==Regulatory){if(reg||length<36)return false;reg=p;}
            if(tag==ArrayWords&&!map){map=p;map_bytes=length;}
            if(tag==ArrayStruct&&!mem){mem=p;mem_bytes=length;}
            at+=4+length;
        }
        if(!service||!reg||!map||!mem||!compatible(service+4)||(map_bytes&3)||map_bytes>128)return false;
        unsigned count=u32(service+72),parsed=0;if(count>16)return false;
        Requirement incoming[16]{};
        for(unsigned at=0;at<mem_bytes;) {
            if(mem_bytes-at<4)return false;
            unsigned length=NabuRmtfs::u16(mem+at),tag=NabuRmtfs::u16(mem+at+2);
            if(length>mem_bytes-at-4||tag!=MemoryRequest||length<16||parsed==count)return false;
            const uint8_t *p=mem+at+4;Requirement r{u32(p),u32(p+4),u32(p+8),u32(p+12)};
            if(!r.unit_size||(r.flags&~7u))return false;
            for(unsigned i=0;i<parsed;++i)if(incoming[i].id==r.id)return false;
            incoming[parsed++]=r;at+=4+length;
        }
        if(parsed!=count)return false;
        // Publish only after all nested TLVs and actual memory requests validate.
        build=u32(service);for(unsigned i=0;i<6;++i)abi[i]=u32(service+4+4*i);
        phy=u32(service+28);chains=u32(service+36);ht_cap=u32(service+40);vht_cap=u32(service+44);
        sys_cap=u32(service+60);max_scan_channels=u32(service+76);
        for(unsigned i=0;i<9;++i)regulatory[i]=u32(reg+4*i);
        memset(services,0,sizeof(services));for(unsigned i=0;i<map_bytes/4;++i)services[i]=u32(map+4*i);
        service_bytes=map_bytes;request_count=count;
        memcpy(requirements,incoming,sizeof(incoming));phase=ServiceReady;elapsed=0;return true;
    }
    // Legacy SERVICE_READY bitmap encodes only FOUR service bits per u32.
    // SERVICE_AVAILABLE extended bitmap is a different event, not decoded here.
    bool service(unsigned id) const {
        return phase>=ServiceReady&&phase<=Ready&&id<service_bytes&&(services[id/4]&(1u<<(id%4)));
    }
    uint64_t memory_bytes(unsigned index,const ResourceConfig &config,unsigned active_peers) const {
        if(index>=request_count)return 0;
        const auto &r=requirements[index];uint64_t units=r.units;
        if(r.flags&4)units=(uint64_t)(active_peers?active_peers:config.words[1])+1;
        else if(r.flags&2)units=(uint64_t)config.words[1]+1;
        else if(r.flags&1)units=(uint64_t)config.words[0]+1;
        return units*(((uint64_t)r.unit_size+3)&~3ULL);
    }
    bool prepare_init(const ResourceConfig &config,unsigned active_peers,const Chunk *chunks,unsigned count) {
        if(phase!=ServiceReady||count>32||(!chunks&&count))return false;
        uint64_t totals[16]{};
        for(unsigned i=0;i<count;++i) {
            unsigned req=0;while(req<request_count&&requirements[req].id!=chunks[i].id)++req;
            if(req==request_count||!chunks[i].bytes||(chunks[i].iova&3)||
               (uint64_t)chunks[i].iova+chunks[i].bytes>0x100000000ULL)return false;
            totals[req]+=chunks[i].bytes;
        }
        for(unsigned i=0;i<request_count;++i)if(totals[i]!=memory_bytes(i,config,active_peers))return false;
        memset(request,0,sizeof(request));put32(request,1);bytes=4;
        auto tlv=[&](unsigned tag,unsigned length){NabuHtc::put16(request+bytes,length);NabuHtc::put16(request+bytes+2,tag);bytes+=4;};
        tlv(Init,28);
        const uint32_t version[]={0x01000000,53,0x5f414351,0x4c4d,0,0};
        for(unsigned i=0;i<6;++i)put32(request+bytes+4*i,version[i]);put32(request+bytes+24,count);bytes+=28;
        tlv(Resources,176);for(unsigned i=0;i<44;++i)put32(request+bytes+4*i,config.words[i]);bytes+=176;
        tlv(ArrayStruct,count*20);
        for(unsigned i=0;i<count;++i) {
            tlv(MemoryChunk,16);put32(request+bytes,chunks[i].id);put32(request+bytes+4,chunks[i].iova);
            put32(request+bytes+8,chunks[i].bytes);put32(request+bytes+12,0);bytes+=16;
        }
        phase=InitPrepared;return true;
    }
    void sent(){if(phase==InitPrepared){phase=WaitingReady;bytes=0;elapsed=0;}}
};
