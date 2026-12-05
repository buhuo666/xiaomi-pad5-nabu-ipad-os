"""Check live Android Wi-Fi/Bluetooth states before collecting target identity."""
from pathlib import Path
import re
from core import load,save,require,sha
from usb_link import query,wait,Pending,probe_timeout,RemoteCommandError,OutcomeUnknown

# Drain the producer, including its exit status. grep -m1 closed dumpsys' pipe early on r5.
# Return state lines and fixed diagnostic *tokens* only; no SSIDs, MACs or paired devices.
def _reader(program,states):
    return ("{ "+program+" 2>&1; printf '\\nNABU_RADIO_RC=%d\\n' \"$?\"; } | sed -n -E "
            "-e '/^NABU_RADIO_RC=[0-9]+$/p' "
            "-e '/^[[:space:]]*(Permission (Denial|denied)|([^[:space:]]+\\.)?SecurityException|cmd: .*([Pp]ermission denied|SecurityException))/s/.*/NABU_RADIO_DENIED/p' "
            "-e '/^[[:space:]]*((cmd: )?Unknown (command|option)|.*sh: (cmd|dumpsys): (not found|inaccessible))/s/.*/NABU_RADIO_UNSUPPORTED/p' "
            "-e '/^\\*\\*\\*.*DUMP TIMEOUT/s/.*/NABU_RADIO_PENDING/p' "
            "-e '/^([[:space:]]*cmd:|[[:space:]]*dumpsys:|[[:space:]]*Can.t find service:|[[:space:]]*Failed to|[[:space:]]*Error dumping service)/{ "
            "/[Ff]ailed transaction|[Dd]ead(ObjectException| object)|DEAD_OBJECT|[Cc]an.t find service|[Ss]ervice .*not found|[Ss]ervice .*unavailable/s/.*/NABU_RADIO_PENDING/p; }' "
            "-e 'y/ABCDEFGHIJKLMNOPQRSTUVWXYZ/abcdefghijklmnopqrstuvwxyz/' -e '/^"+states+"$/p'")

WIFI_STATE=_reader('cmd wifi status','[[:space:]]*wi-?fi[[:space:]]+is[[:space:]]+(enabled|disabled)[[:space:]]*')
BT_STATE=_reader('dumpsys -t 4 bluetooth_manager','[[:space:]]*(state|mstate)[[:space:]]*[:=][[:space:]]*((state_)?(on|off|turning_on|turning_off|ble_on)|10|11|12|13|15)[[:space:]]*')
SOURCES={'wifi':WIFI_STATE,'bluetooth':BT_STATE}
LABEL={'wifi':'Wi-Fi','bluetooth':'蓝牙'}
BT=re.compile(r'(?:state|mstate)\s*[:=]\s*(\w+)',re.I)
BINDER=re.compile(r'(?:Failed transaction(?: \(\d+\))?|DeadObjectException|DEAD_OBJECT|Can.t find service:\s*(?:wifi|bluetooth_manager)|service (?:wifi|bluetooth_manager)(?: is)? (?:not found|unavailable))',re.I)

def parse_state(name,raw):
    lines=[s.strip() for s in raw.decode('utf8','replace').splitlines() if s.strip()]
    label=LABEL[name]
    if not lines or not re.fullmatch(r'NABU_RADIO_RC=\d{1,3}',lines[-1]) or any(s.startswith('NABU_RADIO_RC=') for s in lines[:-1]):
        raise RuntimeError('Android '+label+' 状态查询缺少有效结束标记')
    rc=int(lines.pop().split('=')[1])
    if 'NABU_RADIO_DENIED' in lines:raise RuntimeError('Android '+label+' 服务拒绝查询权限，请检查 Android root 授权')
    if 'NABU_RADIO_UNSUPPORTED' in lines or rc in (126,127):raise RuntimeError('Android '+label+' 状态查询命令不可用')
    if 'NABU_RADIO_PENDING' in lines:raise Pending('Android '+label+' 服务暂未就绪')
    if rc:raise RemoteCommandError('Android',rc,label+' 状态查询失败')
    states=set()
    for line in lines:
        if name=='wifi':
            if m:=re.fullmatch(r'wi-?fi\s+is\s+(enabled|disabled)',line,re.I):states.add('on' if m[1].lower()=='enabled' else 'off')
        elif m:=BT.fullmatch(line):
            value=m[1].upper()
            states.add('off' if value in ('OFF','STATE_OFF','10') else 'on' if value in ('ON','STATE_ON','12') else 'changing')
    if len(states)!=1 or 'changing' in states:raise Pending('Android '+label+' 开关状态暂不能确认')
    return states.pop()

def observe(d,name):
    return parse_state(name,query(d,SOURCES[name],timeout=probe_timeout(8)))

def pair(d):
    return {name:observe(d,name) for name in SOURCES}

def radios_off(d,root):
    root=Path(root);require(not d.recovery and d.pin and d.pin[0]==d.serial and d.pin[-2] is False,'采集无线身份前必须核对本机 Android/root 启动实例')
    before_path=root/'target-inputs/radio-before.json'
    progress=root/'target-inputs/radio-progress.json'
    bound=sha(d.serial.encode());boot=d.pin[-1]
    state=wait('Android Wi-Fi / 蓝牙服务',lambda:pair(d))
    if progress.is_file():
        row=load(progress)
        require(row['device_serial_sha256']==bound,'无线状态收据不属于本机')
        same=row['boot_id']==boot
    else:row={};same=False
    if not same:
        # r5 saved radio-before immediately before both toggles, with no per-command receipt.
        # In that one legacy case only observe (or ask for manual OFF); never guess dispatch.
        legacy=not row and before_path.is_file()
        row=dict(schema=1,device_serial_sha256=bound,boot_id=boot,legacy_unconfirmed=legacy,actions={})
        save(progress,row)
    if not before_path.exists():save(before_path,state)
    warned=set()
    def ready():
        # Decide each action from a fresh read of this service, independent of its peer.
        for name in SOURCES:
            if observe(d,name)=='off':continue
            if name not in row['actions'] and not row['legacy_unconfirmed']:
                row['actions'][name]='about-to-send';save(progress,row)
                try:d.disable_android_radio(name)
                except OutcomeUnknown:
                    row['actions'][name]='usb-reply-unconfirmed'
                except RemoteCommandError as e:
                    if e.environment!='Android' or not BINDER.search(e.detail):
                        row['actions'][name]='failed';save(progress,row);raise
                    row['actions'][name]='binder-reply-unconfirmed'
                else:row['actions'][name]='returned'
                save(progress,row)
            # An old receipt or Binder error does not prove whether the action took effect.
            if observe(d,name)!='off':
                if name not in warned:
                    print('请在平板上确认或手动关闭'+LABEL[name]+'；程序只读回状态，不重复发送关闭命令。',flush=True)
                    warned.add(name)
                raise Pending('等待 Android '+LABEL[name]+' 关闭')
        if pair(d)!={'wifi':'off','bluetooth':'off'}:raise Pending('等待两项无线状态均为关闭')
    wait('Android 无线关闭核对',ready)
    actions=['svc '+k+' disable' for k,v in row['actions'].items() if v!='about-to-send']
    result=dict(wifi='Wifi is disabled',bluetooth='state: OFF',wifi_off=True,bluetooth_off=True,
                previous_state_saved=True,restored=False,commands=actions,actions=dict(row['actions']),
                legacy_observe_only=row['legacy_unconfirmed'],device_serial_sha256=bound,boot_id=boot)
    save(root/'target-inputs/radio-off.json',result)
    return result
