// SPDX-License-Identifier: GPL-2.0-only
// Included by the qualified NabuPower translation unit after its SPMI accessors.
#include "NabuChargerI2c.h"
#include "NabuQc35.h"

static uint64_t fast_now_ms()
{
    uint64_t ns;absolutetime_to_nanoseconds(mach_absolute_time(),&ns);return ns/1000000;
}
static uint64_t fast_temperature_update_ms;
static unsigned fast_last_limit=~0u;

struct NabuChargePins {
    volatile uint32_t *base=nullptr;
    uint32_t config[2]={},output[2]={};
    uint32_t offset(unsigned pin,unsigned reg) {return ((pin+3)*0x1000+reg)/4;}
    void take() {
        for(unsigned pin=0;pin<2;pin++) {
            config[pin]=base[offset(pin,0)];output[pin]=base[offset(pin,4)]&2;
        }
    }
    void restore() {
        for(unsigned pin=0;pin<2;pin++)base[offset(pin,4)]=output[pin];
        for(unsigned pin=0;pin<2;pin++)base[offset(pin,0)]=config[pin];
        __asm__ volatile("dsb sy" ::: "memory");
    }
    void line(bool scl,bool high) {
        unsigned pin=scl?1:0;
        base[offset(pin,4)]=0;
        base[offset(pin,0)]=3|(high?0:0x200);
        __asm__ volatile("dsb sy" ::: "memory");
    }
    bool level(bool scl) {return (base[offset(scl?1:0,4)]&1)!=0;}
    void delay_us(unsigned us) {IODelay(us);}
};

struct NabuFastChargeHost {
    NabuChargePins pins;
    NabuChargerI2c::Bus<NabuChargePins> bus;
    NabuLn8000::Controller<NabuChargerI2c::Bus<NabuChargePins>> pump;
    vm_offset_t dcdc_write=0;
    bool ready=false;
    NabuFastChargeHost():bus(pins,0x51),pump(bus){}
    uint64_t now_ms() {return fast_now_ms();}
    void sleep_ms(unsigned ms) {IOSleep(ms);}
    bool input(NabuQc35::Input &out) {
        uint8_t present,status,result,source_type,typec;
        if(!ready||!usb_read(0x1310,&present)||!usb_read(0x1307,&status)||
           !usb_read(0x1308,&result)||!usb_read(0x1506,&source_type)||!usb_read(0x150b,&typec))return false;
        out={};out.present=(present&0x10)!=0;
        out.data_port=(result&5)!=0;
        out.dedicated=(status&1)&&(result&(2|8|0x20|0x40))&&!out.data_port;
        out.auth_done=(status&4)!=0;out.qc3=(result&0x40)!=0;
        NabuUsbChargeInput source={uint8_t(out.present),status,result,source_type,typec,
            __atomic_load_n(&usb_configuration,__ATOMIC_ACQUIRE)};
        out.base_ma=nabu_usb_input_ma(source);
        // No FG transactions on an ordinary PC port or while detached.
        if(!out.present||out.data_port)return true;
        NabuPowerSample gauge={};
        int temperature=__atomic_load_n(&temperature_centic,__ATOMIC_ACQUIRE);
        uint64_t updated=__atomic_load_n(&fast_temperature_update_ms,__ATOMIC_ACQUIRE);
        out.gauge_valid=temperature!=INT32_MIN&&updated&&now_ms()-updated<=12000&&
                        nabu_read_power(read_registers,&gauge)&&gauge.present;
        if(out.gauge_valid) {
            out.battery_mv=gauge.voltage_mv;out.battery_ma=gauge.current_ma;
            out.battery_deci_c=temperature/10;out.soc=gauge.percent;
        }
        return true;
    }
    bool pmic_read(uint16_t reg,uint8_t &value) {return usb_read(reg,&value);}
    bool pmic_write(uint16_t reg,uint8_t value) {
        if((reg>>8)==0x13)return usb_write(reg,value);
        if(reg!=0x1150||!dcdc_write)return false;
        uint64_t interval;nanoseconds_to_absolutetime(2000000,&interval);
        hakios_spmi_lock();uint64_t start=mach_absolute_time();
        *(volatile uint32_t *)(dcdc_write+0x10)=value;
        __asm__ volatile("dsb sy" ::: "memory");
        *(volatile uint32_t *)dcdc_write=(reg&255u)<<4;
        __asm__ volatile("dsb sy" ::: "memory");
        uint32_t status;
        do{status=mmio_read(dcdc_write+8);}while(!(status&1)&&mach_absolute_time()-start<interval);
        hakios_spmi_unlock();return (status&15)==1;
    }
    bool pmic_update(uint16_t reg,uint8_t mask,uint8_t value) {
        uint8_t old;if(!pmic_read(reg,old))return false;
        return pmic_write(reg,(old&~mask)|(value&mask));
    }
    bool main_limit(unsigned ma) {
        bool ok;
        if(ma==50) {
            // Main charge pump vote in stock nabu: high-current override50mA.
            ok=pmic_write(0x1370,1)&&pmic_update(0x1366,1,1)&&
               pmic_update(0x1342,1,0)&&pmic_update(0x1365,0x10,0x10)&&pmic_update(0x1340,1,0);
        } else ok=nabu_usb_apply_limit(usb_read,usb_write,ma);
        if(ok){usb_input_limit_ma=ma;fast_last_limit=ma;}
        else fast_last_limit=~0u;
        return ok;
    }
    void event(unsigned stage,unsigned reason,unsigned capability,const NabuLn8000::Sample &sample) {
        IOLog("NABU QC35: stage=%u reason=%u capability=%uW vin=%umV iin=%umA vbat=%umV die=%d/10C sys=%#x faults=%#x/%#x\n",
              stage,reason,capability,sample.vin_mv,sample.iin_ma,sample.vbat_mv,
              sample.die_deci_c,sample.system,sample.fault1,sample.fault2);
    }
    void initialize() {
        // This unit's live DT: qup4 GPIO51/52 in TLMM SOUTH; activeLN8000@51.
        pins.base=(volatile uint32_t *)ml_io_map(0x03d30000,0x8000);
        int channel=-1;
        for(unsigned i=0;i<512;i++) {
            uint32_t entry=mmio_read(arb_core+0x900+i*4);
            if(entry&&((entry>>8)&0xfff)==0x211&&(mmio_read(arb_config+0x700+i*4)&7)==0)channel=i;
        }
        if(channel>=0)dcdc_write=ml_io_map(0x0c600000UL+0x10000UL*channel,0x1000);
        ready=pins.base&&dcdc_write&&usb_write_channel;
        IOLog("NABU QC35: transport ready=%u LN8000 I2C0@51 GPIO51/52; DCDC EE0 channel=%d\n",ready,channel);
    }
};
static NabuFastChargeHost fast_charge_host;
static NabuQc35::Controller<NabuFastChargeHost> fast_charge(fast_charge_host);
