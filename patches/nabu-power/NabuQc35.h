// SPDX-License-Identifier: GPL-2.0-only
// nabu QC3.5 negotiation and LN8000 control. Protocol timings/capability bands
// follow MiCode smb5-lib-nabu.c and cp_qc30.c (71b6effd2dfa8f703dd1ea17acd1323b2fd3cf6c).
#pragma once
#include <stdint.h>
#include "NabuLn8000.h"
namespace NabuQc35 {
enum Stage { Idle, Detect, Ramp, StartPump, Charging, Fallback };
enum Reason { None, SourceLost, Temperature, GaugeUnavailable, PumpIO, PmicIO,
              DetectionTimeout, AuthenticationFailed, UnknownCapability,
              PumpFault, VoltageLimit, CurrentLimit, PumpDidNotStart, TaperDone };
struct Input {
    bool present, data_port, dedicated, auth_done, qc3, gauge_valid;
    unsigned base_ma, battery_mv, soc;
    int battery_ma, battery_deci_c;
};
static inline unsigned capability_w(unsigned mv) {
    if(mv>=6650&&mv<=7350)return 18;
    if(mv>=7600&&mv<=8400)return 27;
    if(mv>=8550&&mv<=9800)return 40;
    return 0;
}
static inline bool temperature_ok(const Input &in) {
    return in.gauge_valid && in.battery_deci_c>100 && in.battery_deci_c<450;
}

// Host provides PMIC RMW, input-current votes, a coherent FG+source snapshot,
// time/sleep, and the verified pump controller. No user-space/App selectors.
template<class Host> class Controller {
    Host &hw;
    bool saved=false, pump_ready=false, authorized=false;
    uint8_t old_options=0,old_fsw=0;
    uint64_t started_ms=0,stage_ms=0,taper_ms=0;
    unsigned pulse_count=0;
    bool source(Input &in) {
        return hw.input(in)&&in.present&&!in.data_port&&in.dedicated;
    }
    bool pulse(bool up) {
        Input in;
        if(!source(in)||!temperature_ok(in))return false;
        if(up&&pulse_count>=230)return false;
        if(!hw.pmic_write(0x1343,up?1:2))return false;
        if(up)pulse_count++;else if(pulse_count)pulse_count--;
        return true;
    }
    bool voltage_between(unsigned low,unsigned high,unsigned timeout_ms,unsigned &mv) {
        uint64_t begin=hw.now_ms();
        do {
            Input in;NabuLn8000::Sample s;
            if(!source(in)||!temperature_ok(in)||!hw.pump.sample(s))return false;
            mv=s.vin_mv;
            if(mv>low&&mv<high)return true;
            hw.sleep_ms(5);
        } while(hw.now_ms()-begin<=timeout_ms);
        return false;
    }
    bool authenticate() {
        unsigned mv=0;
        if(!voltage_between(5500,6400,200,mv))return false;
        // SRC_CAP request: +-+-+-, 5 ms spacing, as in the stock nabu driver.
        for(unsigned i=0;i<6;i++) {
            if(!pulse(!(i&1)))return false;
            hw.sleep_ms(5);
        }
        if(!voltage_between(6650,9800,250,mv))return false;
        capability=capability_w(mv);
        if(!capability){reason=UnknownCapability;return false;}
        // Confirm QC3.5: ++--. Never infer it from a QC3 flag alone.
        for(unsigned i=0;i<4;i++) {
            if(!pulse(i<2))return false;
            if(i<3)hw.sleep_ms(5);
        }
        authorized=true;pulse_count=0;return true;
    }
    void fallback(Reason why) {
        reason=why;
        bool stopped=!pump_ready||hw.pump.standby();
        Input in={};bool connected=source(in);
        bool voltage_safe=!connected;
        if(connected&&saved) {
            // Disable autonomous changes, force safe5V, then restore the
            // original detector options. Keep500mA if settle cannot be read.
            bool command=hw.pmic_update(0x1362,0x20,0)&&hw.pmic_write(0x1343,8);
            unsigned mv=0;
            if(command)voltage_safe=voltage_between(4000,5500,1000,mv);
        }
        if(saved) {
            bool a=hw.pmic_update(0x1362,0x64,old_options);
            bool b=hw.pmic_write(0x1150,old_fsw);
            if(!a||!b)reason=PmicIO;
        }
        if(!stopped)reason=PumpIO;
        authorized=false;
        input_override_ma=(connected&&!voltage_safe)?500:0;
        if(input_override_ma&&!hw.main_limit(input_override_ma))reason=PmicIO;
        stage=Fallback;stage_ms=hw.now_ms();hw.event(stage,reason,capability,last);
    }
public:
    Stage stage=Idle;Reason reason=None;
    unsigned capability=0,input_override_ma=0;
    NabuLn8000::Sample last={};
    explicit Controller(Host &host):hw(host){}
    bool active() const {return stage>=Detect&&stage<=Charging;}
    bool authenticated() const {return authorized;}
    void tick() {
        Input in={};
        if(!hw.input(in)) {
            if(active())fallback(GaugeUnavailable);
            return;
        }
        if(!in.present||in.data_port) {
            if(active()||input_override_ma)fallback(SourceLost);
            if(!in.present) {
                stage=Idle;reason=None;saved=false;pump_ready=false;
                authorized=false;capability=0;input_override_ma=0;
            }
            return;
        }
        if(stage==Fallback)return; // A failed attach is not retried indefinitely.
        if(stage==Idle) {
            if(!in.dedicated||!temperature_ok(in)||in.battery_mv<3500||in.battery_mv>=4300||in.soc>=90)return;
            if(!hw.pmic_read(0x1362,old_options)||!hw.pmic_read(0x1150,old_fsw)) {
                stage=Fallback;reason=PmicIO;return;
            }
            saved=true;
            pump_ready=true;
            if(!hw.pump.initialize()){fallback(PumpIO);return;}
            input_override_ma=500;
            if(!hw.main_limit(500)||!hw.pmic_write(0x1150,8)||
               !hw.pmic_update(0x1362,0x64,0x44)||!hw.pmic_write(0x1341,1)) {
                fallback(PmicIO);return;
            }
            stage=Detect;started_ms=stage_ms=hw.now_ms();
            hw.event(stage,None,0,last);return;
        }
        if(!temperature_ok(in)){fallback(in.gauge_valid?Temperature:GaugeUnavailable);return;}
        if(!hw.pump.sample(last)){fallback(PumpIO);return;}
        if(last.hard_fault()||last.die_deci_c>=1000){fallback(PumpFault);return;}
        if(last.vbat_mv<3000||last.vbat_mv>4500||last.vin_mv>10000) {
            fallback(VoltageLimit);return;
        }
        if(stage==Detect) {
            if(in.auth_done&&in.qc3) {
                if(!authenticate()){fallback(reason==UnknownCapability?reason:AuthenticationFailed);return;}
                stage=Ramp;stage_ms=hw.now_ms();hw.event(stage,None,capability,last);
            } else if(hw.now_ms()-started_ms>10000)fallback(DetectionTimeout);
            return;
        }
        if(stage==Ramp) {
            if(hw.now_ms()-stage_ms>30000){fallback(VoltageLimit);return;}
            unsigned target=last.vbat_mv*2+250;
            if(last.vin_mv<target) {
                // Stock ramps with ten20mV steps below7.4V. One step thereafter.
                unsigned count=last.vin_mv<7400?10:1;
                for(unsigned i=0;i<count;i++) {
                    if(!pulse(true)){fallback(PmicIO);return;}
                    hw.sleep_ms(8);
                }
            } else if(last.vin_mv>last.vbat_mv*2+400) {
                if(!pulse(false)){fallback(PmicIO);return;}
            } else {
                if(!hw.pump.start()){fallback(PumpIO);return;}
                stage=StartPump;stage_ms=hw.now_ms();
            }
            return;
        }
        if(stage==StartPump) {
            if(last.switching()) {
                // Nabu's BATTERY_CHARGING_ENABLED=0 vote means main ICL50mA.
                // Retain the primary charger's FCC/FV/JEITA configuration.
                if(!hw.main_limit(50)){fallback(PmicIO);return;}
                input_override_ma=50;stage=Charging;stage_ms=hw.now_ms();
                hw.event(stage,None,capability,last);
            } else if(hw.now_ms()-stage_ms>1000)fallback(PumpDidNotStart);
            return;
        }
        if(stage==Charging) {
            if(!last.switching()){fallback(PumpDidNotStart);return;}
            if(last.vin_mv<last.vbat_mv*2+100){fallback(VoltageLimit);return;}
            if(last.iin_ma>2500||in.battery_ma>4600){fallback(CurrentLimit);return;}
            if(last.iin_ma>200&&last.vin_mv>last.vbat_mv*2+300) {
                if(!hw.pump.enable_reverse_protection()){fallback(PumpIO);return;}
            }
            // The first port targets the stock18W class even on a larger
            // advertised adapter: 2.1A bus,4.2A battery,4.400V loop limits.
            bool down=last.vin_mv>=9500||last.iin_ma>2250||in.battery_ma>4400||
                      last.vbat_mv>=4400||(last.system&0xc0);
            bool up=last.vin_mv<9400&&last.iin_ma<1900&&in.battery_ma<3900&&last.vbat_mv<4350;
            if(down){if(!pulse(false)){fallback(PmicIO);return;}}
            else if(up){if(!pulse(true)){fallback(PmicIO);return;}}
            if(last.vbat_mv>=4300&&in.battery_ma<2200) {
                if(!taper_ms)taper_ms=hw.now_ms();
                if(hw.now_ms()-taper_ms>=5000){fallback(TaperDone);return;}
            } else taper_ms=0;
        }
    }
};
}
