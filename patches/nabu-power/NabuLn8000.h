// SPDX-License-Identifier: GPL-2.0-only
// Register definitions/ADC equations derived from Lion Semiconductor/Xiaomi's
// ln8000_charger.c at MiCode nabu-r-oss 71b6effd2dfa8f703dd1ea17acd1323b2fd3cf6c.
// This controller retains overvoltage, overcurrent, and die thermal protection.
#pragma once
#include <stdint.h>
namespace NabuLn8000 {
struct Sample {
    uint32_t vin_mv,vbat_mv,iin_ma;
    int die_deci_c;
    uint8_t system,safety,fault1,fault2;
    bool switching() const {return (system&0x0f)==4;}
    bool hard_fault() const {return (safety&0x48)||(fault1&0xca)||(fault2&0x80);}
};
static inline Sample decode(const uint8_t status[4],const uint8_t adc[10]) {
    Sample s={};s.system=status[0];s.safety=status[1];s.fault1=status[2];s.fault2=status[3];
    s.iin_ma=(((uint32_t)(adc[1]&3)<<8)|adc[0])*4890/1000;
    s.vin_mv=(((uint32_t)(adc[3]&0x3f)<<4)|(adc[2]>>4))*16;
    s.vbat_mv=(((uint32_t)(adc[6]&3)<<8)|adc[5])*5;
    int raw=((adc[7]&0x0f)<<6)|((adc[6]&0xfc)>>2);
    s.die_deci_c=(935-raw)*4350/1000;
    if(s.die_deci_c < -250)s.die_deci_c=-250;
    if(s.die_deci_c > 1600)s.die_deci_c=1600;
    return s;
}
template<class Registers> class Controller {
    Registers &io;
    bool identified=false;
public:
    explicit Controller(Registers &registers):io(registers){}
    bool update(uint8_t reg,uint8_t mask,uint8_t value) {
        uint8_t old,after;
        if(!io.read_register(reg,old))return false;
        uint8_t wanted=(old&~mask)|(value&mask);
        if(old!=wanted&&!io.write_register(reg,wanted))return false;
        return io.read_register(reg,after)&&((after&mask)==(wanted&mask));
    }
    bool identify() {uint8_t id=0;identified=io.read_register(0,id)&&id==0x42;return identified;}
    bool standby() {return identified&&update(0x1e,9,8);}
    bool initialize() {
        if(!identify()||!standby())return false;
        // 4.400V float -> hardware battery OVP ~4.488V, below board alarm4.525V.
        // 11V hardware VAC OVP; software stops/tunes down at9.5V.
        // 2.3A input regulation; hardware OCP margin0.7A, software2.5A trip.
        if(!io.write_register(0x28,(4400000-3725000)/5000)||
           !update(0x20,0x0c,0x04)||!update(0x1b,0x7f,46)||
           !update(0x21,0x7c,0)||!update(0x1c,0xf6,0xc6)||
           !update(0x25,0xf0,0)||!update(0x1e,4,0))return false;
        // ADC continuous measurements are needed during negotiation. Preserve
        // existing external NTC routing; temperature is also checked via FG.
        if(!update(0x23,0xe0,0x40))return false;
        uint8_t channels;
        if(!io.read_register(0x24,channels)||!io.write_register(0x24,channels|0x3e)||
           !update(0x23,0xe0,0xc0)||!update(0x29,0x80,0x80)||
           !io.write_register(0x27,0x0e))return false;
        // Clear the voltage-qualification latch while still in standby.
        uint8_t timer;
        return io.read_register(0x26,timer)&&io.write_register(0x26,timer|4)&&
               io.write_register(0x26,timer&~4);
    }
    bool sample(Sample &result) {
        uint8_t status[4],adc[10];
        if(!identified||!io.read_block(0x03,status,4)||!update(0x26,2,2))return false;
        bool ok=io.read_block(0x09,adc,10);
        bool resumed=update(0x26,2,0);
        if(!ok||!resumed)return false;
        result=decode(status,adc);return true;
    }
    bool start() {return identified&&update(0x1e,4,0)&&update(0x1e,9,0);}
    bool enable_reverse_protection() {return identified&&update(0x1e,4,4);}
};
}
