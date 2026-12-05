"""ADB smart socket protocol: distinguish unsent requests from lost action replies.

The USB server remains the bundled ADB. This client never starts another daemon
because an established listener timed out, and never parses localized CLI errors.
"""
from pathlib import Path
import ctypes,os,re,socket,struct,subprocess,time,shutil,json
from usb_link import AdbNotDispatched,AdbDetached,AdbServerUnavailable,RecoveryReplyLost

class Client:
    def __init__(self,adb,root,address=('127.0.0.1',5037),connector=socket.create_connection):
        self.adb=str(adb);self.root=Path(root);self.address=address;self.connector=connector;self.launched=False
        self.environment=environment_adb();self.start_attempts=[]
    def record(self,stage,**fields):
        folder=self.root/'adb-host';folder.mkdir(exist_ok=True)
        with (folder/'events.jsonl').open('a',encoding='utf8') as f:
            f.write(json.dumps(dict(time=time.time(),stage=stage,**fields),ensure_ascii=False)+'\n')
    @staticmethod
    def exact(s,n):
        parts=[]
        while n:
            b=s.recv(n)
            if not b:raise EOFError('ADB socket closed before reply completed')
            parts.append(b);n-=len(b)
        return b''.join(parts)
    @classmethod
    def status(cls,s):
        tag=cls.exact(s,4)
        if tag==b'OKAY':return
        if tag==b'FAIL':
            n=int(cls.exact(s,4),16)
            if n>65536:raise ValueError('ADB error length exceeds limit')
            raise AdbNotDispatched('ADB 拒绝请求，命令尚未发送到设备：'+cls.exact(s,n).decode(errors='replace'))
        raise ValueError('Invalid ADB reply tag')
    @classmethod
    def request(cls,s,text):
        b=text.encode('utf8')
        if len(b)>65535:raise ValueError('ADB request exceeds 65535 bytes')
        s.sendall(f'{len(b):04x}'.encode()+b);cls.status(s)
    def start_once(self):
        # Only connection-refused can reach this path, never timeout. The mutex
        # coordinates independent installer processes while a server starts.
        if self.launched or os.name!='nt':return
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.CreateMutexW.argtypes=[ctypes.c_void_p,ctypes.c_bool,ctypes.c_wchar_p];kernel.CreateMutexW.restype=ctypes.c_void_p
        kernel.WaitForSingleObject.argtypes=[ctypes.c_void_p,ctypes.c_uint32]
        kernel.ReleaseMutex.argtypes=[ctypes.c_void_p];kernel.CloseHandle.argtypes=[ctypes.c_void_p]
        handle=kernel.CreateMutexW(None,False,'Local\\NabuInstallerADB5037')
        if not handle:raise AdbNotDispatched('无法取得 ADB 启动锁，尚未发送设备命令')
        acquired=False
        try:
            acquired=kernel.WaitForSingleObject(handle,0) in (0,0x80)
            if not acquired:raise AdbNotDispatched('另一个进程正在启动 ADB；等待其就绪')
            try:
                with self.connector(self.address,timeout=1):return
            except ConnectionRefusedError:pass
            except OSError as e:raise AdbNotDispatched('ADB 本机连接尚未就绪，不启动第二个服务：'+str(e)) from e
            folder=self.root/'adb-host';folder.mkdir(exist_ok=True)
            self.launched=True
            # Existing running servers are always reused above. For a missing
            # server, try host environment first, packaged binary only on an
            # explicit failed start. A live slow start never triggers a second.
            for binary in startup_candidates(self.environment,self.adb):
                source='environment' if binary==self.environment else 'bundled'
                self.start_attempts.append(binary);self.record('start-server',source=source,binary=binary)
                print(('正在启动电脑环境中的 ADB：' if source=='environment' else '电脑环境 ADB 不可用，尝试包内 ADB：')+binary,flush=True)
                try:
                    with (folder/'server.log').open('ab',buffering=0) as log:
                        child=subprocess.Popen([binary,'-L','tcp:127.0.0.1:5037','server','nodaemon'],stdin=subprocess.DEVNULL,
                            stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
                except OSError as e:
                    self.record('start-failed',source=source,error=str(e));continue
                deadline=time.monotonic()+45
                while time.monotonic()<deadline:
                    try:
                        with self.connector(self.address,timeout=1):
                            self.record('server-ready',source=source,binary=binary);return
                    except OSError:
                        if child.poll() is not None:
                            self.record('start-failed',source=source,exit_code=child.returncode);break
                        time.sleep(.2)
                else:raise AdbNotDispatched('ADB 服务仍在启动；保留启动进程，不启动第二个服务')
            raise AdbNotDispatched('环境及包内 ADB 均未启动成功，见 adb-host/server.log；不重复启动')
        finally:
            if acquired:kernel.ReleaseMutex(handle)
            kernel.CloseHandle(handle)
    def connect(self,timeout):
        try:
            try:s=self.connector(self.address,timeout=min(timeout,5))
            except ConnectionRefusedError:
                self.start_once();s=self.connector(self.address,timeout=min(timeout,5))
            s.settimeout(timeout);return s
        except AdbNotDispatched:raise
        except OSError as e:
            self.record('connect-failed-unsent',error=str(e),winerror=getattr(e,'winerror',None))
            raise AdbNotDispatched('电脑本机 ADB 连接失败，尚未发送设备命令：'+str(e)) from e
    def host(self,service,timeout):
        try:
            with self.connect(timeout) as s:
                self.request(s,service);n=int(self.exact(s,4),16)
                if n>65535:raise ValueError('ADB host reply too large')
                return self.exact(s,n)
        except AdbNotDispatched:raise
        except (OSError,EOFError,ValueError) as e:raise AdbNotDispatched('ADB 主机查询未完成，尚未发送设备命令：'+str(e)) from e
    def open_transport(self,serial,timeout):
        if not re.fullmatch(r'[A-Za-z0-9_.:-]+',serial):raise ValueError('Invalid ADB serial')
        s=self.connect(timeout)
        try:self.request(s,'host:transport:'+serial);return s
        except BaseException as e:
            s.close()
            if isinstance(e,AdbNotDispatched):raise
            if isinstance(e,(OSError,EOFError,ValueError)):raise AdbNotDispatched('ADB 设备选择未完成，尚未发送命令：'+str(e)) from e
            raise
    def execute(self,serial,command,timeout,stdin=None):
        s=self.open_transport(serial,timeout)
        try:
            # From the start of this request onward, any uncertain reply is NOT
            # safe to replay. The caller must inspect its original RAM ticket.
            if stdin is not None:
                # Legacy exec cannot reliably half-close stdin through all ADB
                # servers. shell_v2 has an explicit CloseStdin control packet.
                self.request(s,'shell,v2,raw:'+command)
                for at in range(0,len(stdin),65536):
                    data=stdin[at:at+65536];s.sendall(b'\x00'+struct.pack('<I',len(data))+data)
                s.sendall(b'\x04'+bytes(4));parts=[]
                while True:
                    tag=self.exact(s,1)[0];n=struct.unpack('<I',self.exact(s,4))[0]
                    if n>1<<20:raise ValueError('ADB shell packet too large')
                    data=self.exact(s,n)
                    if tag in (1,2):parts.append(data)
                    elif tag==3 and n in (1,4):return b''.join(parts)
                    else:raise ValueError('Invalid ADB shell packet')
            self.request(s,'exec:'+command)
            parts=[]
            while b:=s.recv(1<<20):parts.append(b)
            return b''.join(parts)
        except AdbNotDispatched:raise  # explicit FAIL is a non-dispatch response
        except (OSError,EOFError,ValueError) as e:raise RecoveryReplyLost('ADB 命令已进入发送阶段，回复不明；仅核对原回执：'+str(e)) from e
        finally:s.close()
    def push(self,serial,source,remote,timeout):
        source=Path(source)
        if not remote.startswith('/') or '\x00' in remote or ',' in remote:raise ValueError('Invalid remote path')
        s=self.open_transport(serial,timeout);sent=False
        try:
            self.request(s,'sync:')
            path=(remote+',33206').encode()  # S_IFREG | 0666, same as a standard file push.
            sent=True;s.sendall(b'SEND'+struct.pack('<I',len(path))+path)
            with source.open('rb') as f:
                while data:=f.read(65536):s.sendall(b'DATA'+struct.pack('<I',len(data))+data)
            s.sendall(b'DONE'+struct.pack('<I',int(source.stat().st_mtime)&0xffffffff))
            tag=self.exact(s,4);n=struct.unpack('<I',self.exact(s,4))[0]
            if tag==b'FAIL':
                if n>65536:raise ValueError('ADB sync error too long')
                raise RuntimeError('ADB 文件传输失败：'+self.exact(s,n).decode(errors='replace'))
            if tag!=b'OKAY' or n!=0:raise ValueError('Invalid ADB sync response')
            return b''
        except AdbNotDispatched:raise
        except (OSError,EOFError,ValueError) as e:
            if not sent:raise AdbNotDispatched('ADB 传输通道未就绪，文件尚未发送：'+str(e)) from e
            raise RecoveryReplyLost('ADB 文件已进入发送阶段；仅核对原文件摘要：'+str(e)) from e
        finally:s.close()
    def run(self,args,timeout,stdin=None):
        if args==['devices']:return b'List of devices attached\n'+self.host('host:devices',timeout)+b'\n'
        if len(args)<3 or args[0]!='-s':raise ValueError('Unsupported native ADB invocation')
        serial=args[1];cmd=args[2:]
        if cmd[:1]==['exec-out'] and len(cmd)==2:return self.execute(serial,cmd[1],timeout,stdin)
        if cmd[:1]==['shell']:
            if len(cmd)==3 and cmd[1]=='-T':return self.execute(serial,cmd[2],timeout,stdin)
            if len(cmd)==2:return self.execute(serial,cmd[1],timeout,stdin)
        if len(cmd)==3 and cmd[0]=='push':return self.push(serial,cmd[1],cmd[2],timeout)
        if cmd==['reboot','bootloader']:
            s=self.open_transport(serial,timeout)
            try:self.request(s,'reboot:bootloader');return b''
            except AdbNotDispatched:raise
            except (OSError,EOFError,ValueError) as e:raise RecoveryReplyLost('ADB 重启请求的回复不明；不重发') from e
            finally:s.close()
        raise ValueError('Unsupported native ADB operation: '+str(cmd[:1]))

def environment_adb():
    found=shutil.which('adb')
    if found:return str(Path(found).resolve())
    for key in ('ANDROID_SDK_ROOT','ANDROID_HOME'):
        value=os.environ.get(key)
        if value:
            p=Path(value)/'platform-tools'/('adb.exe' if os.name=='nt' else 'adb')
            if p.is_file():return str(p.resolve())
    return None

def startup_candidates(environment,bundled):
    values=[environment,bundled] if environment else [bundled]
    result=[]
    for item in values:
        if not any(os.path.normcase(os.path.abspath(item))==os.path.normcase(os.path.abspath(v)) for v in result):result.append(item)
    return result
