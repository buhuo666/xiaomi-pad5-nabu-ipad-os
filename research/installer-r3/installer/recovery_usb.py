"""Constrained Recovery userdata preflight. Never retry a device mutation or start Recovery."""
from pathlib import Path
import re,shlex,subprocess,time
from recovery_checks import with_helper
from core import RecoveryReplyLost,AdbDetached,load,save,require
from usb_link import wait, choose, Pending, WrongLink, query

END='NABU_REC_OK'
NotReady=Pending

def bound_available(device):
    raw=device.run([device.adb,'devices'],timeout=5).decode().splitlines()
    require(raw and raw[0].strip()=='List of devices attached','ADB 枚举结果不完整')
    rows=[s.split() for s in raw[1:] if s.strip()]
    if not rows:raise NotReady()
    if not (len(rows)==1 and len(rows[0])>=2 and rows[0][0]==device.serial):raise WrongLink('Recovery 连接的设备与原会话不同或不唯一')
    if rows[0][1] not in ('device','recovery'):raise Pending('ADB '+rows[0][1])

def completed(device,body,timeout=12,action=False):
    # exec-out may not convey the remote exit code. Empty stdout never means "no holders".
    cmd='set -e; '+body+'; echo '+END
    raw=device.shell(cmd,timeout=timeout) if action else query(device,cmd,timeout=timeout)
    lines=raw.decode(errors='replace').splitlines()
    require(lines and lines[-1]==END,'Recovery 查询或命令未返回完整结束标记，停止：'+body[:90])
    return lines[:-1]

def expected_name(old):
    users=[x for x in old.entries if x['name']=='userdata']
    require(len(users)==1 and isinstance(users[0]['index'],int) and users[0]['index']>0,'原 GPT 没有唯一 userdata')
    return 'sda'+str(users[0]['index'])

def target(device,root):
    inv=load(root/'device/target/inventory.json')
    fields=completed(device,'v=$(getprop ro.twrp.version); h=$(getprop ro.serialno); if [ -z "$h" ]; then h=$(getprop ro.boot.serialno); fi; '
        'printf "%s\\n" "$v" "$(getprop ro.product.device)" "$h" "$(getprop ro.boot.slot_suffix)" "$(getprop sys.boot_completed)"; '
        'id -u; cat /sys/devices/soc0/serial_number; cat /proc/sys/kernel/random/boot_id',timeout=8)
    if not (len(fields)==8 and fields[0] and fields[1]=='nabu' and fields[2]==inv['hardware_serial'] and fields[3]==inv['properties']['ro.boot.slot_suffix'] and fields[4]!='1' and fields[5]=='0' and fields[6]==str(inv['soc_identity']['serial_number'])):raise WrongLink('目标 TWRP/root、槽位或 SoC 不同')
    require(re.fullmatch('[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}',fields[7]),'Recovery 缺少启动实例标识')
    return fields[7]

class Session:
    def __init__(self,d,root):
        self.d=d;self.root=Path(root);self.serial=d.serial;self.boot=None;self.reconnections=0
        self.connect()
    def connect(self):
        def check():
            require(self.d.serial==self.serial,'会话 ADB 序号变化')
            bound_available(self.d);new=target(self.d,self.root)
            if self.boot is not None and self.boot!=new:raise WrongLink('Recovery 已重启，不能接续原启动实例')
            return new
        self.boot=wait('userdata 连接核对',check)
    def restore(self):
        self.reconnections+=1
        print('Recovery 的 ADB 暂时断开，等待原设备重新枚举；不会重发卸载、分区或格式化命令。',flush=True)
        self.connect()
    def read(self,cmd):
        def check():
            try:return completed(self.d,cmd)
            except (AdbDetached,RecoveryReplyLost,subprocess.TimeoutExpired):
                self.restore();raise Pending('重新核对 userdata')
        return wait('读取 userdata 状态',check)
    def once(self,cmd):
        try:completed(self.d,cmd,timeout=35,action=True)
        except (AdbDetached,RecoveryReplyLost,subprocess.TimeoutExpired):self.restore()  # caller checks actual postcondition

def mount_state(s):
    v=s.read('state=off; for mi in /proc/self/mountinfo /proc/1/mountinfo; do '
             'if grep -qE "^[0-9]+ [0-9]+ [^ ]+ [^ ]+ /data " "$mi"; then state=mounted; else test "$?" = 1; fi; done; echo "$state"')
    require(v in (['mounted'],['off']),'无法读取 /data 挂载状态')
    return v[0]

def path_guard(name):
    require(re.fullmatch('sda[1-9][0-9]*',name),'userdata 设备节点不正确')
    return 'p=$(readlink -f /dev/block/by-name/userdata); test "$p" = /dev/block/'+name+'; '

def unmounted(block):
    # A read error in grep must stop rather than being interpreted as no matches.
    return ('v=$(cat /sys/class/block/'+block+'/dev); test -n "$v"; '
            'for mi in /proc/self/mountinfo /proc/1/mountinfo; do '
            'if grep -qE "^[0-9]+ [0-9]+ $v " "$mi"; then exit 71; else test "$?" = 1; fi; done')

def guard_offline(s,name):
    # Verify /data itself as well as direct references and dm holders of the expected userdata extent.
    require(mount_state(s)=='off','/data 仍处于挂载状态，未写入分区表')
    s.read(path_guard(name)+'h=$(ls -A /sys/class/block/'+name+'/holders); test -z "$h"; '+unmounted(name))

def _receipt(root,stage):
    require(stage in ('gpt','format'),'未知 userdata 离线阶段')
    if stage=='format' and (Path(root)/'recovery-usb/format-repair-enter').is_file():
        return Path(root)/'userdata-format-repair-offline.json'
    return Path(root)/('userdata-offline.json' if stage=='gpt' else 'userdata-format-offline.json')

def prepare(d,root,old,*,stage='gpt'):
    root=Path(root);name=expected_name(old);s=Session(d,root);guard=path_guard(name);path=_receipt(root,stage)
    if stage=='format':
        repair=root/'recovery-usb/format-repair-enter'
        refresh=load(repair if repair.is_file() else root/'recovery-usb/recovery-refresh')
        require(refresh['phase']=='verified' and refresh['boot_id']==s.boot,'格式化准备不在已核对的分区刷新启动')
    prior=load(path) if path.is_file() else {}
    def note(phase,**kw):save(path,dict(stage=phase,purpose=stage,implementation='r4',**kw,transport_reconnections=s.reconnections,boot_id=s.boot,userdata=name,**({'format_issued':False} if stage=='format' else {'gpt_write_issued':False})))
    s.read(guard+'test -d /sys/class/block/'+name+'/holders')
    if mount_state(s)=='mounted':
        require(not(prior.get('stage')=='unmount-about-to-send' and prior.get('boot_id')==s.boot),'本次 Recovery 上次卸载的结果不明确且 /data 仍挂载；不自动重发')
        note('unmount-about-to-send');s.once(guard+'twrp unmount /data')
        require(mount_state(s)=='off','卸载 /data 未得到确认；不重发命令，不写 GPT。请检查 TWRP 后用原工作目录接续。')
        note('unmount-verified')
    holders=s.read(guard+'ls -1 /sys/class/block/'+name+'/holders')
    for h in holders:
        require(re.fullmatch(r'dm-[0-9]+',h),'userdata 仍有不支持的占用：'+h)
        prefix=f'/sys/class/block/{h}/';vs=s.read(guard+'cat '+prefix+'dm/name')
        require(len(vs)==1 and re.fullmatch(r'[A-Za-z0-9_.-]+',vs[0]),'无效的 userdata 映射名')
        mapper=shlex.quote(vs[0]);check=(guard+'sl=$(ls -1 '+prefix+'slaves); test "$sl" = '+name+'; '
            'others=$(ls -A '+prefix+'holders); test -z "$others"; m=$(cat '+prefix+'dm/name); test "$m" = '+mapper+'; '+unmounted(h))
        s.read(check)
        if prior.get('stage')=='remove-idle-mapping-about-to-send' and prior.get('boot_id')==s.boot:
            if prior.get('implementation')=='r4':
                require(prior.get('mapping')!=h,'上次普通移除回执不明且原映射仍存在；不自动重发')
            else:
                # The r3 pending receipt did not record the name or errno. Only absence of its
                # only removal program in the same Recovery proves that command could not run.
                require(not s.read('command -v dmsetup || true'),'r3 上次映射移除结果不明确；保留现场，不重复执行')
        with with_helper(d,s.boot) as helper:
            args=' '+name+' '+h+' '+mapper+' '+shlex.quote(s.boot)
            rows=s.read(check+'; '+helper+' inspect'+args)
            require(len(rows)==1 and re.fullmatch(r'NABU_DM_STATUS open=[0-9]+',rows[0]),'无法确认映射引用计数')
            count=int(rows[0].split('=')[-1]);require(count==0,f'userdata 映射仍有 {count} 个打开引用；未尝试移除或写 GPT')
            note('remove-idle-mapping-about-to-send',mapping=h)
            s.once(check+'; '+helper+' remove-if-idle'+args)
        require(h not in s.read(guard+'ls -1 /sys/class/block/'+name+'/holders'),'旧映射仍在使用；未重发移除命令')
    guard_offline(s,name);note('verified-offline')

def recheck(d,root,old,*,stage='gpt'):
    root=Path(root);rec=load(_receipt(root,stage));name=expected_name(old);s=Session(d,root)
    require(rec['stage']=='verified-offline' and rec['userdata']==name and rec['boot_id']==s.boot,'Recovery 启动实例或 userdata 离线收据已变化')
    guard_offline(s,name)
