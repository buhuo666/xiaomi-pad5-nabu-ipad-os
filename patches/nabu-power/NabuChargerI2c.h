// SPDX-License-Identifier: BSD-2-Clause-Patent
// Byte-register I2C for the nabu charger bus. Address is explicit per device.
#pragma once
#include <stdint.h>
namespace NabuChargerI2c {
enum Error { Ok, BusNotIdle, ClockHeldLow, AddressNack, RegisterNack, ReadAddressNack, DataNack };
template<class Pins> class Bus {
    Pins &pins; uint8_t address; Error failure=Ok;
    void delay() { pins.delay_us(5); }
    bool high() {
        pins.line(true,true);
        for(unsigned i=0;i<100;i++){if(pins.level(true))return true;delay();}
        failure=ClockHeldLow;return false;
    }
    bool start() {
        pins.line(false,true);delay();if(!high())return false;
        delay();pins.line(false,false);delay();pins.line(true,false);delay();return true;
    }
    bool stop() {
        pins.line(true,false);pins.line(false,false);delay();bool ok=high();
        delay();pins.line(false,true);delay();return ok;
    }
    bool bit(bool out,bool &in) {
        pins.line(false,out);delay();if(!high())return false;
        delay();in=pins.level(false);pins.line(true,false);delay();return true;
    }
    bool byte_out(uint8_t value,Error error) {
        bool in;
        for(int i=7;i>=0;i--)if(!bit((value>>i)&1,in))return false;
        if(!bit(true,in))return false;
        if(in){failure=error;return false;}return true;
    }
    bool byte_in(uint8_t &value,bool more) {
        bool in;value=0;
        for(unsigned i=0;i<8;i++){if(!bit(true,in))return false;value=uint8_t((value<<1)|in);}
        return bit(!more,in);
    }
    bool begin() {
        failure=Ok;pins.take();pins.line(false,true);pins.line(true,true);delay();
        if(!pins.level(false)||!pins.level(true)){failure=BusNotIdle;pins.restore();return false;}
        return true;
    }
    bool finish(bool ok) { bool stopped=stop();pins.restore();return ok&&stopped; }
public:
    Bus(Pins &io,uint8_t slave):pins(io),address(slave){}
    bool read_block(uint8_t reg,uint8_t *data,unsigned count) {
        if(!count || !begin())return false;
        bool ok=start()&&byte_out(uint8_t(address<<1),AddressNack)&&byte_out(reg,RegisterNack)
            &&start()&&byte_out(uint8_t((address<<1)|1),ReadAddressNack);
        for(unsigned i=0;ok&&i<count;i++)ok=byte_in(data[i],i+1<count);
        return finish(ok);
    }
    bool read_register(uint8_t reg,uint8_t &value) {return read_block(reg,&value,1);}
    bool write_register(uint8_t reg,uint8_t value) {
        if(!begin())return false;
        return finish(start()&&byte_out(uint8_t(address<<1),AddressNack)&&byte_out(reg,RegisterNack)
                      &&byte_out(value,DataNack));
    }
    Error error() const {return failure;}
};
}
