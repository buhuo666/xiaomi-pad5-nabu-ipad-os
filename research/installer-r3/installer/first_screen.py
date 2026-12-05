"""First-screen diagnostic. Only local host receipts, USB GetValue, existing pairing and read services."""
from pathlib import Path
import contextlib,datetime,hashlib,hmac,json,os,plistlib,re,socket,ssl,struct,sys,tempfile,time
from collections import Counter
sys.path.insert(0,str(Path(__file__).resolve().parent))

def recv(s,n):
    if not 0<=n<=8<<20:raise ValueError('unexpected packet size')
    b=bytearray()
    while len(b)<n:
        part=s.recv(n-len(b))
        if not part:raise EOFError()
        b+=part
    return bytes(b)
def mux(stack,req):
    s=stack.enter_context(socket.create_connection(('127.0.0.1',27015),timeout=4));s.settimeout(4)
    raw=plistlib.dumps(dict(ClientVersionString='nabu-readonly',ProgName='nabu-first-screen',kLibUSBMuxVersion=3,**req))
    s.sendall(struct.pack('<4I',len(raw)+16,1,8,1)+raw);n,v,k,tag=struct.unpack('<4I',recv(s,16));assert (v,k,tag)==(1,8,1)
    return s,plistlib.loads(recv(s,n-16))
def connect(stack,identifier,port):
    s,r=mux(stack,dict(MessageType='Connect',DeviceID=identifier,PortNumber=socket.htons(port)))
    if r.get('Number')!=0:raise ConnectionError('MuxConnect')
    return s
def exchange(s,p):
    raw=plistlib.dumps(dict(Label='nabu-first-screen',**p));s.sendall(struct.pack('>I',len(raw))+raw)
    n,=struct.unpack('>I',recv(s,4));return plistlib.loads(recv(s,n))
def pinned_context(rec):
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT);ctx.check_hostname=False;ctx.verify_mode=ssl.CERT_NONE
    # Use a user-private temporary directory, never the shared report folder. Do not copy the pairing record.
    with tempfile.TemporaryDirectory(prefix='nabu-usb-tls-') as folder:
        cert=Path(folder)/'host.pem';key=Path(folder)/'host.key'
        cert.write_bytes(rec['HostCertificate']);key.write_bytes(rec['HostPrivateKey']);ctx.load_cert_chain(cert,key)
    want=ssl.PEM_cert_to_DER_cert(rec['DeviceCertificate'].decode())
    def wrap(stack,s):
        sock=stack.enter_context(ctx.wrap_socket(s))
        if not hmac.compare_digest(sock.getpeercert(binary_form=True),want):raise ValueError('pair certificate mismatch')
        return sock
    return wrap
def afc_init_state(s):
    path=b'/NabuInstallInitialize/state.json\0';seq=0
    def cmd(op,args=b''):
        nonlocal seq
        seq+=1;s.sendall(struct.pack('<8s4Q',b'CFA6LPAA',40+len(args),40+len(args),seq,op)+args)
        magic,n,_,i,op=struct.unpack('<8s4Q',recv(s,40))
        if magic!=b'CFA6LPAA' or i!=seq:raise ValueError('AFC response')
        data=recv(s,n-40)
        if op==1 and struct.unpack('<Q',data)[0]:raise OSError('AFC object unavailable')
        return data
    info=cmd(10,path).rstrip(b'\0').split(b'\0');size=int(dict(zip(info[::2],info[1::2]))[b'st_size'])
    if not 0<size<=1024*1024:raise ValueError('AFC size')
    h=cmd(13,struct.pack('<Q',1)+path);assert len(h)==8
    try:
        buf=b''
        while len(buf)<size:
            v=cmd(15,h+struct.pack('<Q',min(65536,size-len(buf))))
            if not v:raise EOFError()
            buf+=v
    finally:cmd(20,h)
    doc=json.loads(buf);sr=doc.get('steps',{}).get('activate_springboard',{})
    return {**{k:doc[k] for k in ('status','failed_stage','services_refreshed') if k in doc},'springboard_refresh_passed':sr.get('passed')}

def count_line(line,cs):
    text=line.decode(errors='replace')
    for p in ('Setup','SpringBoard','backboardd'):
        if re.search(r'\b'+p+r'\[\d+\]',text):
            cs[p+':messages']+=1
        if re.search(r'\b'+p+r'\b|com\.apple\.'+p+r'\b',text,re.I) and re.search(r'crashed|SIGABRT|SIGSEGV|watchdog termination|exited with (?:signal|status)|jetsam',text,re.I):
            cs[p+':exit_or_fault_mentions']+=1
def host_state(root):
    if not root:return {}
    root=Path(root);path=root/'deployment-state.json'
    if not path.is_file():return {'session_found':False}
    d=json.loads(path.read_bytes());steps=d.get('steps',{});out={'session_found':True,'profile':d.get('profile_name'),'steps':{k:steps[k].get('status') for k in ('write-gpt','format','payload-write','esp-write','temporary-boot') if k in steps}}
    for rel,field in [('output/chain-manifest.json','default_entry'),('output/boot.json','temporary_boot_attempts'),('partition-plan.json','ram_gib')]:
        if (root/rel).is_file():out[field]=json.loads((root/rel).read_bytes()).get(field)
    return out
def expected_system(root):
    cfg=json.loads(((Path(root) if root else Path(__file__).resolve().parents[1])/'configs/firmware.json').read_bytes())
    return cfg['product'],cfg['version'],cfg['build']

def wait_boot_identity(root):
    """For a lost final fastboot reply, use only unpaired GetValue; never issue another boot."""
    from usb_link import wait,Pending,WrongLink
    label=(Path(root)/'target-inputs/personalized/compatibility-label.txt').read_text().strip()
    if not label:raise ValueError('缺少本机系统身份')
    def probe():
        try:
            with contextlib.ExitStack() as st:
                _,r=mux(st,dict(MessageType='ListDevices'))
                ds=[d for d in r['DeviceList'] if d['Properties'].get('ConnectionType')=='USB']
                if not ds:raise Pending('等待 iPadOS 原生 USB')
                if len(ds)!=1:raise WrongLink('有多台原生 USB 设备')
                sock=connect(st,ds[0]['DeviceID'],62078)
                vals=tuple(exchange(sock,dict(Request='GetValue',Key=k)).get('Value') for k in ('SerialNumber','ProductType','ProductVersion','BuildVersion'))
                if not all(vals):raise Pending('系统身份尚不能读取')
                if vals!=(label,*expected_system(root)):raise WrongLink('连接的 iPadOS 系统与本机会话不符')
                return True
        except (EOFError,OSError) as e:raise Pending('等待 Apple USB 服务或设备') from e
    return wait('核对临时启动结果',probe)

def diagnose(root):
    doc={'host_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'device_writes':False,'pair_requested':False}
    try:doc['installer']=host_state(root)
    except Exception as e:doc['installer_receipt_read']=type(e).__name__
    with contextlib.ExitStack() as st:
        try:
            _,r=mux(st,dict(MessageType='ListDevices'));devices=[x for x in r['DeviceList'] if x['Properties'].get('ConnectionType')=='USB'];doc['native_usb_devices']=len(devices)
            if len(devices)!=1:return doc
            device=devices[0];i=device['DeviceID'];con=connect(st,i,62078)
            for k in ('ProductType','ProductVersion','BuildVersion','ActivationState','PasswordProtected'):
                v=exchange(con,dict(Request='GetValue',Key=k))
                if 'Value' in v:doc[k]=v['Value']
            if (doc.get('ProductType'),doc.get('ProductVersion'),doc.get('BuildVersion'))!=expected_system(root):return doc
            if root and (Path(root)/'target-inputs/personalized/compatibility-label.txt').is_file():
                sn=exchange(con,dict(Request='GetValue',Key='SerialNumber')).get('Value')
                if sn:
                    doc['target_matches_session']=sn==(Path(root)/'target-inputs/personalized/compatibility-label.txt').read_text().strip()
                    if not doc['target_matches_session']:return doc
            device_id=device['Properties']['SerialNumber'];wrap=None;session=None
            if not re.fullmatch('[0-9A-Fa-f-]{8,64}',device_id):return doc
            record=Path(os.environ.get('PROGRAMDATA','C:/ProgramData'))/'Apple/Lockdown'/(device_id+'.plist')
            if record.is_file():
                cred=plistlib.loads(record.read_bytes());start=exchange(con,dict(Request='StartSession',HostID=cred['HostID'],SystemBUID=cred['SystemBUID']))
                if start.get('EnableSessionSSL') and start.get('SessionID'):
                    wrap=pinned_context(cred);con=wrap(st,con);session=start['SessionID']
                else:doc['existing_pair_error']=start.get('Error','unavailable')
            doc['paired_session']=bool(session)
            def svc(name):
                rep=exchange(con,dict(Request='StartService',Service=name))
                if not rep.get('Port'):return None
                s=connect(st,i,rep['Port'])
                if rep.get('EnableServiceSSL'):return wrap(st,s) if wrap else None
                return s
            if session:
                try:
                    af=svc('com.apple.afc');doc['initializer']=afc_init_state(af) if af else {'status':'not_readable'}
                except Exception as e:doc['initializer_read']=type(e).__name__
            try:
                stream=svc('com.apple.syslog_relay');doc['syslog_available']=bool(stream)
                if stream:
                    stream.settimeout(1);end=time.monotonic()+15;cs=Counter();tail=b'';observed=0
                    while time.monotonic()<end:
                        try:raw=stream.recv(65536)
                        except socket.timeout:continue
                        if not raw:break
                        observed+=len(raw);lines=(tail+raw).replace(b'\0',b'\n').split(b'\n');tail=lines.pop()[-16384:]
                        for line in lines:count_line(line,cs)
                    doc['log_bytes_seen']=observed;doc['ui_mentions']=dict(cs)
            except Exception as e:doc['syslog_read']=type(e).__name__
            if session:
                try:exchange(con,dict(Request='StopSession',SessionID=session))
                except Exception:pass
        except Exception as e:doc['usb_observation_error']=type(e).__name__
    return doc
if __name__=='__main__':
    print('只连接停在彩色背景的平板，保持亮屏。此工具不重启、不配对、不写入平板。')
    folder=input('原 nabu-work-… 目录（可留空）：').strip().strip('"')
    from usb_link import wait,Pending,WrongLink,Cancelled
    def attached():
        doc=diagnose(folder)
        if doc.get('native_usb_devices',0)>1 or doc.get('target_matches_session') is False:raise WrongLink('连接设备不同或不唯一')
        if doc.get('usb_observation_error') or not doc.get('native_usb_devices'):raise Pending('等待 iPadOS 原生 USB')
        return doc
    try:report=wait('首屏诊断',attached)
    except Cancelled as e:print(e);sys.exit(1)
    p=Path(__file__).resolve().parents[1]/'first-screen-report.json';p.write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
    print(json.dumps(report,indent=2,ensure_ascii=False));print('请发回：'+str(p))
