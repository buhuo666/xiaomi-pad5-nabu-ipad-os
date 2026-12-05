"""USB policy for the deployment wizard. Only operations explicitly marked as reads can replay."""
import re
import base64
import binascii
from contextvars import ContextVar
import shlex
import subprocess
import sys
import time
import uuid
import os
from pathlib import Path


class AdbDetached(RuntimeError): pass
class AdbServerUnavailable(AdbDetached): pass
class AdbNotDispatched(AdbServerUnavailable): pass
class RecoveryReplyLost(RuntimeError): pass
class OutcomeUnknown(RecoveryReplyLost): pass
class Pending(RuntimeError): pass
class WrongLink(RuntimeError): pass
class Cancelled(RuntimeError): pass
class RemoteCommandError(RuntimeError):
    """A complete response with a remote exit status, not a transport disconnect."""
    def __init__(self,environment,rc,detail):
        self.environment,self.rc,self.detail=environment,rc,detail
        super().__init__(f'{environment} 命令退出码 {rc}'+('：'+detail if detail else ''))
WAIT_SECONDS=120
_window=ContextVar('usb_wait_window',default=None)


def choose(reason):
    print('\n'+str(reason),flush=True)
    while True:
        try: answer=input('1 重新连接并核对原设备（不重发写入或启动）；0 终止并保留工作目录 [1]：').strip()
        except (EOFError, KeyboardInterrupt): raise Cancelled('已取消交互；原工作目录和步骤收据已保留。') from None
        if answer in ('','1'):return
        if answer=='0':raise Cancelled('已按选择终止；请保留原工作目录。')
        print('请输入 1 或 0。',flush=True)


def wait(label,probe,interval=WAIT_SECONDS):
    """No total deadline: a window expiring offers a choice instead of ending the session."""
    active();win=_window.get();token=None
    if win is None:
        win=[time.monotonic()+interval];token=_window.set(win)
    first=True
    try:
        while True:
            try:return probe()
            except (WrongLink,Pending,AdbDetached,RecoveryReplyLost,subprocess.TimeoutExpired) as e:
                if first:
                    print(f'{label}：正在等待原设备连接或就绪，每轮 {interval} 秒（{e}）…',flush=True);first=False
                remaining=win[0]-time.monotonic()
                if remaining<=0:
                    choose(f'{label}：{interval} 秒内未取得原设备的有效回复。{e}');win[0]=time.monotonic()+interval
                else:time.sleep(min(1,remaining))
    finally:
        if token is not None:_window.reset(token)

def probe_timeout(default):
    win=_window.get()
    return default if win is None else min(default,max(0.05,win[0]-time.monotonic()))


def query(d,cmd,**kw):
    # Lightweight transports in offline tests expose shell only.
    return getattr(d,'query',d.shell)(cmd,**kw)


def binary_query(d,cmd,*,size=None,max_bytes=16*1024**2,timeout=120):
    """Read bytes through root shells that may enable terminal LF-to-CRLF conversion."""
    from core import require
    require(type(max_bytes) is int and 0<max_bytes<=16*1024**2 and
            (size is None or type(size) is int and 0<=size<=max_bytes),'无效的二进制读取范围')
    # pipefail propagates dd/cat errors even if base64 encoded a partial result.
    # The enclosing _shell token remains authoritative for the full command status.
    text=query(d,'set -o pipefail; command -v base64 >/dev/null || exit 127; sh -c '+shlex.quote(cmd)+' | base64',timeout=timeout)
    bound=4*((max_bytes+2)//3)
    require(len(text)<=2*bound+4096,'设备编码回复超出读取范围')
    compact=re.sub(rb'[ \t\r\n]+',b'',text)
    require(len(compact)<=bound,'设备编码数据超出读取范围')
    try:data=base64.b64decode(compact,validate=True)
    except (binascii.Error,ValueError) as e:raise RuntimeError('设备读取的 base64 数据无效') from e
    require(base64.b64encode(data)==compact,'设备读取的 base64 编码不完整或非规范')
    require(len(data)<=max_bytes and (size is None or len(data)==size),'设备二进制读取长度与预期不符')
    return data

def active():
    # A finally block for tmpfs cleanup must not restart the wait after the user chose 0.
    err=sys.exc_info()[1]
    if isinstance(err,Cancelled):raise err


def detached(msg,serial,fastboot=False):
    basic=r"(?:device '"+re.escape(serial or '')+r"' not found|device (?:offline|unauthorized\.?|still connecting)|no devices/emulators found|closed|transport (?:error|is closing)|connection (?:reset by peer|closed))"
    for line in msg.splitlines():
        line=line.strip()
        if re.fullmatch(r'(?:adb(?:\.exe)?:\s*)?(?:error:\s*)?'+basic,line,re.I):return True
        if re.fullmatch(r"(?:adb(?:\.exe)?:\s*)?(?:error:\s*)?(?:failed to (?:copy|read|write|get feature set).*?: |cannot connect.*?: |protocol fault \([^)]*\): )(?:no response: )?"+basic,line,re.I):return True
        if fastboot and re.search(r'(?i)(?:< waiting for .* >|status (?:read|write) failed|usb (?:read|write) failed|no such device|device disconnected|cannot read status|write to device failed)',line) and 'remote:' not in line.lower():return True
    return False


def server_unavailable(msg):
    # r8 failed while reconnecting: the host daemon, not a remote shell command,
    # returned this error. Let the existing read/ticket policy handle the outage.
    old=any(re.fullmatch(r'adb(?:\.exe)?:\s*(?:error:\s*)?(?:(?:connect failed|failed to get feature set):\s*)?'
                           r'cannot connect to daemon at [^\r\n]+',line.strip(),re.I)
               for line in msg.splitlines())
    if old:return True
    lines={line.strip().lower() for line in msg.splitlines()}
    # Actual Windows daemon-start failure after an unresponsive existing server
    # still owns 5037. Require the host startup sequence; never classify a bare
    # device-shell error with similar words as a transport error.
    return ('* failed to start daemon' in lines and
            bool(lines & {'error: cannot connect to daemon','adb: error: cannot connect to daemon','adb.exe: error: cannot connect to daemon'}) and
            ('could not read ok from adb server' in lines or
             any(re.fullmatch(r'\* daemon not running; starting now at (?:tcp:\d+|[^\s]+)',line) for line in lines)))


PIN_CMD=('printf "%s\\n" "$(getprop ro.product.device)" "$(getprop ro.serialno)" "$(getprop ro.boot.serialno)" '
         '"$(getprop ro.boot.slot_suffix)" "$(getprop ro.twrp.version)" "$(getprop sys.boot_completed)"; '
         'id -u; cat /sys/devices/soc0/serial_number; cat /proc/sys/kernel/random/boot_id')


class Transport:
    def __init__(self,root,serial=None,runner=subprocess.run):
        self.root=Path(root);self.serial=serial;self.runner=runner;self.recovery=False
        self.adb=str(self.root/'host/platform-tools/adb.exe');self.fastboot=str(self.root/'host/platform-tools/fastboot.exe')
        self.pin=None;self.expected_boot=None;self.previous_boot=None;self.fb_slot=None
        self.reconnections=0;self.last_transition_uncertain=False
        self._smart=None
        if type(self) is Transport and runner is subprocess.run and os.name=='nt':
            from adb_socket import Client
            self._smart=Client(self.adb,self.root)

    def run(self,args,timeout=120,*,stdin_bytes=None):
        if self._smart is not None and str(args[0])==self.adb:
            return self._smart.run(list(map(str,args[1:])),timeout,stdin_bytes)
        r=self.runner(list(map(str,args)),capture_output=True,timeout=timeout,**({'input':stdin_bytes} if stdin_bytes is not None else {}))
        if r.returncode:
            msg=r.stderr.decode(errors='replace').strip()
            if str(args[0])==self.adb and server_unavailable(msg):
                raise AdbServerUnavailable('电脑上的 ADB 服务连接失败；等待服务恢复后核对原设备：'+msg)
            if str(args[0]) in (self.adb,self.fastboot) and detached(msg,self.serial,str(args[0])==self.fastboot):raise AdbDetached('USB 连接中断：'+msg)
            raise RuntimeError(f'命令失败 ({r.returncode}): '+msg)
        return r.stdout

    def _adb(self,*args,timeout=120):
        if not self.serial:raise RuntimeError('ADB 序号尚未绑定')
        return self.run([self.adb,'-s',self.serial,*args],timeout)

    def _shell(self,cmd,timeout=120):
        from recovery_checks import shell_result
        token='NABU_RC_'+uuid.uuid4().hex
        outer='sh -c '+shlex.quote(cmd)+'; rc=$?; printf '+shlex.quote('\\n'+token+':%d\\n')+' "$rc"'
        return shell_result(self._adb('exec-out',('sh -c ' if self.recovery else 'su -c ')+shlex.quote(outer),timeout=timeout),token,
                            'Recovery' if self.recovery else 'Android')

    def _guarded(self,cmd,timeout):
        active()
        if self.pin:cmd='if [ "$(cat /proc/sys/kernel/random/boot_id)" != '+self.pin[-1]+' ]; then echo NABU_CHANGED_BOOT; exit 197; fi; '+cmd
        try:return self._shell(cmd,timeout)
        except RemoteCommandError as e:
            if e.rc==197 and e.detail=='NABU_CHANGED_BOOT':raise WrongLink('启动实例已变化，命令没有执行') from e
            raise

    def _select(self):
        lines=self.run([self.adb,'devices'],timeout=probe_timeout(5)).decode().splitlines()
        if not lines or lines[0].strip()!='List of devices attached':raise RuntimeError('ADB 枚举结果无法识别')
        rows=[l.split() for l in lines[1:] if l.strip()]
        if not rows:raise Pending('USB 未枚举')
        if len(rows)!=1 or len(rows[0])<2 or (self.serial and rows[0][0]!=self.serial):raise WrongLink('连接设备与原会话不同或不唯一')
        serial,state=rows[0][:2]
        if state in ('offline','unauthorized','connecting','authorizing'):raise Pending('ADB '+state+'；如有授权弹窗，请在平板上确认')
        if state not in ('device','recovery'):raise WrongLink('设备 USB 状态为 '+state)
        self.serial=serial
        return state

    def select(self):
        def ready():
            state=self._select()
            if not self.recovery and state!='device':raise WrongLink('正在等待 Android，设备仍处于 '+state)
            return self.serial
        return wait('ADB',ready)

    def _mode_probe(self,state):
        # Some TWRPs enumerate as "device". A USB label alone never proves readiness.
        fields=self._adb('shell','echo "$(getprop ro.twrp.version)"; echo "$(getprop sys.boot_completed)"; echo NABU_MODE',
                         timeout=probe_timeout(8)).decode().splitlines()
        if len(fields)!=3 or fields[-1]!='NABU_MODE':raise RecoveryReplyLost('模式查询回复不完整')
        twrp,completed=(v.strip() for v in fields[:2])
        if completed=='1':
            if twrp or state=='recovery':raise WrongLink('Recovery 与 Android 的启动状态矛盾')
            return 'android'
        if twrp and completed in ('','0'):return 'recovery'
        raise Pending('已见原设备，等待 TWRP 或 Android 启动属性就绪')

    def mode(self):
        return wait('辨认设备运行环境',lambda:self._mode_probe(self._select()))

    def _bind(self):
        from core import load,require
        state=self._select()
        if self._mode_probe(state)!=('recovery' if self.recovery else 'android'):raise WrongLink('连接的是另一种启动环境')
        raw=self._shell(PIN_CMD,timeout=probe_timeout(10)).decode().splitlines()
        if len(raw)!=9:raise RecoveryReplyLost('启动身份回复不完整')
        model,hw,alt,slot,twrp,completed,uid,soc,boot=raw
        if not model or not (hw or alt) or not slot or not boot:raise Pending('启动属性尚未就绪')
        if bool(twrp)!=self.recovery or (completed=='1')==self.recovery:raise WrongLink('运行环境变化')
        if model!='nabu' or slot not in ('_a','_b'):raise WrongLink('机型或槽位不匹配')
        require(uid=='0' and soc.isdigit(),'ADB/root 或 SoC 身份不可用')
        require(re.fullmatch('[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}',boot),'无效的启动实例')
        key=(self.serial,hw or alt,slot,soc,self.recovery,boot)
        p=self.root/'device/target/inventory.json'
        if p.is_file():
            i=load(p)
            if (i['adb_serial'],i['hardware_serial'],i['properties']['ro.boot.slot_suffix'],str(i['soc_identity']['serial_number']))!=key[:4]:
                raise WrongLink('硬件序号、槽位或 SoC 与原会话不同')
        if (self.expected_boot and self.expected_boot!=boot) or (self.pin and self.pin!=key) or self.previous_boot==boot:
            raise WrongLink('启动实例不同或未完成预期重启，不会接续写入')
        self.pin=key
        return boot

    def wait_android(self,seconds=WAIT_SECONDS):
        self.recovery=False;return wait('Android/root',self._bind,seconds)
    def wait_recovery(self,seconds=WAIT_SECONDS):
        self.recovery=True;return wait('临时 Recovery',self._bind,seconds)

    def _restore(self,detail):
        self.reconnections+=1
        label='电脑 ADB 服务暂不可用' if isinstance(detail,AdbServerUnavailable) else 'ADB 连接或回复中断'
        print(label+'，等待原设备并核对启动实例：'+str(detail)[:180],flush=True)
        return wait('重新连接',self._bind)

    def _before_action(self):
        active()
        if not self.pin:raise RuntimeError('设备动作前尚未核对启动实例')
        wait('发送前核对 USB',self._select)

    def query(self,cmd,timeout=120):
        # A healthy long-running read (e.g. hashing several GiB) does not consume
        # any of the first reconnect window.
        try:return self._guarded(cmd,timeout)
        except (WrongLink,AdbDetached,RecoveryReplyLost,subprocess.TimeoutExpired) as exc:
            first=exc
        self._restore(first)
        def read():
            try:return self._guarded(cmd,timeout)
            except WrongLink as e:self._restore(e);raise Pending('重新读取本项')
            except (AdbDetached,RecoveryReplyLost,subprocess.TimeoutExpired) as e:
                self._restore(e);raise Pending('重新读取本项')
        return wait('只读核对',read)

    def _once(self,fn):
        while True:
            try:return fn()
            except AdbNotDispatched as e:self._restore(e)  # no request bytes reached the device
            except (AdbDetached,RecoveryReplyLost,subprocess.TimeoutExpired) as e:
                self._restore(e)
                raise OutcomeUnknown('已重新连接；上一命令回执不明，不会重发。') from e

    def disable_android_radio(self,name):
        """The authoritative completion test for these two actions is their live OFF state."""
        if self.recovery or name not in ('wifi','bluetooth') or not self.pin or self.pin[-2] is not False:
            raise RuntimeError('无线开关操作需要本机已核对的 Android/root')
        self._before_action()
        try:return self._once(lambda:self._guarded('svc '+name+' disable',timeout=12))
        except WrongLink as e:
            self._restore(e)
            raise OutcomeUnknown('原启动实例已重新核对；仅检查无线实际状态') from e

    def shell(self,cmd,timeout=120):
        # Keep exit status and the small stdout of actions in *RAM*. If USB loses the reply,
        # poll this ticket in the original boot. Never put the action in a retry callback.
        from core import require
        import recovery_checks
        self._before_action()
        tmp='/tmp' if self.recovery else '/dev'
        folder=tmp+'/nabu-usb-'+uuid.uuid4().hex
        start=('set -e; case "$(stat -f -c %T '+tmp+')" in tmpfs|ramfs|rootfs) ;; *) exit 78;; esac; '
               'umask 077; mkdir '+folder+'; cd '+folder+'; set +e; sh -c '+shlex.quote(cmd)+
               ' >out 2>&1; rc=$?; printf "%d\\n" "$rc" >partial && mv partial done || exit 78; cat out; exit "$rc"')
        def result():
            raw=self.query('cd '+folder+' 2>/dev/null && test -f done || { echo pending; exit 0; }; cat done; cat out',timeout=15)
            head,sep,data=raw.partition(b'\n')
            # done/pending is a text receipt; do not normalize the following bytes.
            if head.endswith(b'\r'):head=head[:-1]
            if head==b'pending':raise Pending('上个命令没有完成回执；只复核，不重发')
            require(sep and re.fullmatch(rb'[0-9]{1,3}',head),'设备动作回执不完整')
            return recovery_checks.shell_result(data+b'\nNABU_SAVED:'+head+b'\n','NABU_SAVED','Recovery' if self.recovery else 'Android')
        try:
            while True:
                try:return self._guarded(start,timeout)
                except AdbNotDispatched as e:self._restore(e)
                except WrongLink as e:
                    # Guard explicitly proved non-dispatch. Revalidate, then issue this one action.
                    self._restore(e);return self.shell(cmd,timeout)
                except (AdbDetached,RecoveryReplyLost,subprocess.TimeoutExpired) as e:
                    self._restore(e);return wait('核对已发出的命令',result)
        finally:
            if sys.exc_info()[0] is None:
                try:self._guarded('rm -f '+folder+'/out '+folder+'/done && rmdir '+folder,3)
                except (RuntimeError,subprocess.TimeoutExpired):pass

    def _transition(self,fn):
        self.last_transition_uncertain=False
        while True:
            try:return fn()
            except AdbNotDispatched as e:self._restore(e)
            except (AdbDetached,RecoveryReplyLost,subprocess.TimeoutExpired) as e:
                self.last_transition_uncertain=True
                print('启动切换命令的 USB 回执不明；只等待目标模式，不再发送该命令。',flush=True)
                return None

    def adb_call(self,*args,timeout=120):
        if args==('reboot','bootloader'):
            self._before_action();wait('切换启动模式前核对原设备',self._bind)
            value=self._transition(lambda:self._adb(*args,timeout=timeout))
            self.previous_boot=self.pin[-1] if self.pin else None;self.pin=None;self.expected_boot=None
            return value
        if args[:1]==('push',) and len(args)==3:
            from core import digest
            self._before_action();self.query('true',timeout=8)
            try:return self._once(lambda:self._adb(*args,timeout=timeout))
            except OutcomeUnknown:
                expected=digest(Path(args[1]));remote=shlex.quote(str(args[2]))
                def verify():
                    raw=self.query('if test -f '+remote+'; then sha256sum '+remote+'; fi').split()
                    if not raw or raw[0].decode()!=expected:raise Pending('原文件传输未得到完整摘要，不重发')
                    return b''
                return wait('核对已发出的文件',verify)
        raise RuntimeError('未声明 USB 命令的重连语义：'+str(args[:2]))

    def _fb_enum(self):
        if not self.serial:raise RuntimeError('Fastboot 序号未绑定')
        rows=[s.split() for s in self.run([self.fastboot,'devices'],timeout=probe_timeout(5)).decode().splitlines() if s.strip()]
        if not rows:raise Pending('fastboot 未枚举')
        if len(rows)!=1 or rows[0][:2]!=[self.serial,'fastboot']:raise WrongLink('fastboot 序号不同或不唯一')
        return True

    def _fb(self,*args,timeout):
        r=self.runner([self.fastboot,'-s',self.serial,*map(str,args)],capture_output=True,timeout=timeout)
        text=(r.stdout+r.stderr).decode(errors='replace')
        if r.returncode:
            if detached(text,self.serial,True):raise AdbDetached('fastboot USB 连接中断')
            raise RuntimeError('Fastboot 命令失败：'+text)
        return text

    def getvar(self,name):
        def read():
            self._fb_enum()
            text=self._fb('getvar',name,timeout=probe_timeout(8))
            m=re.search(r'(?m)(?:^|\s)'+re.escape(name)+r':\s*([^\r\n]+)',text)
            if not m:raise RuntimeError('Fastboot 缺少 '+name)
            return m[1].strip()
        return wait('读取 fastboot '+name,read)

    def wait_fastboot(self,slot,seconds=WAIT_SECONDS):
        from core import require
        def verify():
            self._fb_enum()
            if self.getvar('product')!='nabu' or self.getvar('current-slot')!=slot.lstrip('_'):raise WrongLink('fastboot 产品或槽位不符')
            require(self.getvar('unlocked')=='yes','Bootloader 未解锁')
        wait('fastboot',verify,seconds);self.fb_slot=slot

    def fb(self,*args,timeout=120):
        if args[:1] not in (('boot',),('reboot',)) or not self.fb_slot:raise RuntimeError('未核对 fastboot 设备或不是临时启动命令')
        self.wait_fastboot(self.fb_slot);self.fb_slot=None
        return self._transition(lambda:self._fb(*args,timeout=timeout))

    def read(self,device,offset,size):
        from core import require,MIB
        require(re.fullmatch(r'/dev/block/sd[a-z]\d*',device),'Unexpected block path')
        require(offset>=0 and size>0 and offset%4096==size%4096==0 and size<=16*MIB,'Invalid bounded read')
        return binary_query(self,f'dd if={device} bs=4096 skip={offset//4096} count={size//4096} 2>/dev/null',size=size,max_bytes=size)
