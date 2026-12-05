"""Deployment journal, explicit target transport and pure partition planning."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import struct
import subprocess
import time
import uuid
import zlib
from gpt_codec import GPT
from usb_link import Transport, AdbDetached, RecoveryReplyLost, query

GIB=1<<30
MIB=1<<20

def require(ok,message):
    if not ok:raise RuntimeError(message)

def load(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def save(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix(path.suffix+'.new')
    temp.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    for delay in (0.025,0.05,0.1,0.2,None):
        try:
            temp.replace(path)
            return
        except PermissionError as exc:
            if os.name!='nt' or getattr(exc,'winerror',None) not in (5,32,33) or delay is None:raise
            time.sleep(delay)
def digest(path):
    with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def sha(data):return hashlib.sha256(data).hexdigest()

def read_required(device,command,timeout=120):
    # Observed on this Recovery just after USB comes up: a successful ADB
    # query occasionally returns no bytes. Retry this read only.
    for attempt in range(3):
        raw=query(device,command,timeout=timeout)
        if raw:
            return raw
        if attempt<2:time.sleep(0.25)
    raise RuntimeError('Recovery 只读查询连续返回空值：'+command+'；未跳过校验')

def read_number(device,command):
    raw=read_required(device,command).strip()
    require(raw.isdigit(),'设备参数不是有效数字：'+command)
    return int(raw)

def pid_running(pid):
    if os.name=='nt':
        import ctypes
        from ctypes import wintypes
        api=ctypes.WinDLL('kernel32',use_last_error=True)
        api.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD];api.OpenProcess.restype=wintypes.HANDLE
        api.GetExitCodeProcess.argtypes=[wintypes.HANDLE,ctypes.POINTER(wintypes.DWORD)]
        api.CloseHandle.argtypes=[wintypes.HANDLE]
        handle=api.OpenProcess(0x1000,False,int(pid))
        if not handle:return False
        try:
            code=wintypes.DWORD();return bool(api.GetExitCodeProcess(handle,ctypes.byref(code))) and code.value==259
        finally:api.CloseHandle(handle)
    try:os.kill(pid,0);return True
    except ProcessLookupError:return False

class Journal:
    def __init__(self,root):
        self.root=Path(root);self.path=self.root/'deployment-state.json'
        self.data=load(self.path) if self.path.exists() else {'schema':1,'steps':{},'created':time.time(),'device_operations':False}
    def flush(self):save(self.path,self.data)
    def step(self,name,fn,destructive=False):
        row=self.data['steps'].get(name)
        if row and row['status']=='done':return row['result']
        require(not row or not destructive,
                f'{name} 已开始但没有完成收据。禁止自动重试；先检查设备和本地记录。')
        self.data['steps'][name]={'status':'running','started':time.time(),'destructive':destructive};self.flush()
        try:
            result=fn()
        except BaseException as e:
            self.data['steps'][name].update(status='failed',error=str(e));self.flush();raise
        self.data['steps'][name].update(status='done',result=result,finished=time.time());self.flush()
        return result

def split_userdata(gpt: GPT,total_gib:int):
    require(type(total_gib) is int and total_gib>=32,'iPadOS 总空间必须为整数 GiB，至少 32')
    require(gpt.sector==4096,'nabu 部署要求 4096 字节逻辑块')
    require(not any(x['name'] in ('nabu_esp','nabu_system') for x in gpt.entries),
            '已存在 iPadOS 分区：本入口为首次安装，不能重建或覆盖已有 Data。')
    users=[e for e in gpt.entries if e['name']=='userdata']
    require(len(users)==1,'必须有唯一 userdata 分区')
    user=users[0]
    require(user['index'] not in (35,36),'userdata 占用内核要求的 35/36 编号')
    require(user['end']==max(x['end'] for x in gpt.entries),'userdata 必须是最后占用分区')
    require(all(x['index'] not in (35,36) for x in gpt.entries),'GPT 35/36 必须为空')
    alignment=MIB//gpt.sector;end=(user['end']+1)//alignment*alignment-1
    start=end+1-total_gib*GIB//gpt.sector
    require((start-user['start'])*gpt.sector>=16*GIB,'选定容量需至少保留 16GiB Android userdata')
    count=gpt.h['count']
    if count<36:
        # Grow only inside the regions already read from BOTH copies. A compact
        # table with slots 35/36 already present needs no extra metadata sectors.
        count=min(128,gpt.h['blocks']*gpt.sector//128)
        require(count>=36,'GPT 原预留区容不下 35/36 号分区，不能自动分区')
        begin,end_table=len(gpt.table),count*128
        require(not any(gpt.primary[8192+begin:8192+end_table]) and not any(gpt.backup[begin:end_table]),
                'GPT 扩表区域存在非零内容')
    table=bytearray(gpt.table)+bytearray(count*128-len(gpt.table))
    user_index=user['index']-1
    struct.pack_into('<Q',table,user_index*128+40,start-1)
    for index,name,first,last,kind in [(35,'nabu_esp',start,start+4*GIB//4096-1,'c12a7328-f81f-11d2-ba4b-00a0c93ec93b'),
                                      (36,'nabu_system',start+4*GIB//4096,end,'0fc63daf-8483-4772-8e79-3d69d8477de4')]:
        e=bytearray(128);e[:16]=uuid.UUID(kind).bytes_le;e[16:32]=uuid.uuid4().bytes_le
        struct.pack_into('<QQQ',e,32,first,last,0);e[56:56+len(name)*2]=name.encode('utf-16-le')
        table[(index-1)*128:index*128]=e
    primary,backup=bytearray(gpt.primary),bytearray(gpt.backup)
    primary[8192:8192+len(table)]=table;backup[:len(table)]=table
    for region,at in [(primary,4096),(backup,len(backup)-4096)]:
        struct.pack_into('<I',region,at+80,count)
        struct.pack_into('<I',region,at+88,zlib.crc32(table));struct.pack_into('<I',region,at+16,0)
        struct.pack_into('<I',region,at+16,zlib.crc32(region[at:at+92]))
    new=GPT(bytes(primary),bytes(backup),4096,gpt.total)
    # Every pre-existing entry except userdata's end and both CRCs stays byte-identical.
    for i in range(gpt.h['count']):
        if i not in (user_index,34,35):require(gpt.table[i*128:(i+1)*128]==new.table[i*128:(i+1)*128],'Unrelated partition changed')
    before=bytearray(gpt.table[user_index*128:(user_index+1)*128]);after=bytearray(new.table[user_index*128:(user_index+1)*128]);before[40:48]=after[40:48]
    require(before==after,'userdata identity/start changed')
    return new,dict(mode='erase-android-userdata',total_gib=total_gib,userdata_number=user['index'],
        old_userdata_bytes=(user['end']-user['start']+1)*4096,new_userdata_bytes=(start-user['start'])*4096,
        partitions=new.entries,esp_bytes=4*GIB,system_bytes=(total_gib-4)*GIB,
        original_gpt_entry_count=gpt.h['count'],new_gpt_entry_count=count,
        erase_scope=['Android userdata (apps, accounts, files, encryption state)'],
        host_backup_is_gpt_only=True)

def rebuild_layout(gpt: GPT,total_gib:int,resize=False):
    require(gpt.sector==4096,'nabu 重建要求 4096 字节逻辑块')
    require(type(total_gib) is int and total_gib>=32,'iPadOS 总空间至少 32GiB')
    def one(name):
        found=[e for e in gpt.entries if e['name']==name]
        require(len(found)==1,'现有分区缺失或重名：'+name);return found[0]
    user,esp,system=one('userdata'),one('nabu_esp'),one('nabu_system')
    require(esp['index']==35 and system['index']==36,'现有 iPadOS 分区编号不匹配当前内核')
    require((esp['end']-esp['start']+1)*4096==4*GIB,'现有 ESP 不是 4GiB')
    require(esp['end']+1==system['start'],'现有 iPadOS 分区不是连续区域')
    previous_total=(system['end']-esp['start']+1)*4096
    old_user=(user['end']-user['start']+1)*4096
    if not resize:
        require(total_gib*GIB==previous_total,'保留 Android 的重装不改变分区大小；调整容量请选择 resize')
        new=gpt;returned=0;new_user=old_user
    else:
        require(user['end']+1==esp['start'],'userdata 与 iPadOS 区域不相邻，不能自动归还空间')
        require(system['end']==max(e['end'] for e in gpt.entries),'iPadOS 区域不是磁盘最后使用区域')
        start=system['end']+1-total_gib*GIB//4096
        require(start*4096%MIB==0,'新边界没有按 MiB 对齐')
        new_user=(start-user['start'])*4096
        require(new_user>=16*GIB,'调整后至少保留 16GiB Android userdata')
        table=bytearray(gpt.table)
        for e,first,last in ((user,user['start'],start-1),(esp,start,start+4*GIB//4096-1),(system,start+4*GIB//4096,system['end'])):
            struct.pack_into('<QQ',table,(e['index']-1)*128+32,first,last)
        p,b=bytearray(gpt.primary),bytearray(gpt.backup)
        p[8192:8192+len(table)]=table;b[:len(table)]=table
        for data,at in ((p,4096),(b,len(b)-4096)):
            struct.pack_into('<I',data,at+88,zlib.crc32(table));struct.pack_into('<I',data,at+16,0)
            struct.pack_into('<I',data,at+16,zlib.crc32(data[at:at+92]))
        new=GPT(bytes(p),bytes(b),4096,gpt.total)
        changed={user['index'],35,36}
        for index in range(1,gpt.h['count']+1):
            a=gpt.table[(index-1)*128:index*128];c=new.table[(index-1)*128:index*128]
            if index in changed:require(a[:32]+a[48:]==c[:32]+c[48:],'分区身份字段被更改')
            else:require(a==c,'重建改动了无关分区')
        returned=new_user-old_user
        require(returned==previous_total-total_gib*GIB,'释放空间没有完整归还 Android')
    return new,dict(mode='resize' if resize else 'reinstall',total_gib=total_gib,
        previous_ipados_bytes=previous_total,old_userdata_bytes=old_user,new_userdata_bytes=new_user,
        android_bytes_returned=max(0,returned),android_bytes_taken=max(0,-returned),
        userdata_number=user['index'],partitions=new.entries,esp_bytes=4*GIB,system_bytes=(total_gib-4)*GIB,
        changes_gpt=resize,format_android=resize,
        erase_scope=['Android userdata and encryption state','iPadOS system, apps, accounts and Data','nabu_esp'] if resize else
                    ['iPadOS system, apps, accounts and Data','nabu_esp'],
        previous_logs_must_be_backed_up=False)


def installation_started(steps):
    # A no-backup reinstall starts at format, without ever creating write-gpt.
    return bool({'old-install-backup','old-log-clear','write-gpt','format',
                 'payload-write','esp-write','temporary-boot'}.intersection(steps))


def backup_policy(root,mode,plan,steps,serial):
    """New plans skip old ESP/log backups; saved plans retain their original scope."""
    root=Path(root)
    require(plan['mode']==mode and load(root/'partition-plan.json')==plan,'分区计划与原会话不一致。')
    backup=plan.get('previous_logs_must_be_backed_up',mode!='fresh')
    require(mode in ('fresh','reinstall','resize') and type(backup) is bool
            and (mode!='fresh' or backup is False)
            and plan['changes_gpt'] is (mode!='reinstall') and plan['format_android'] is (mode!='reinstall'),
            '原会话的备份、分区或格式化范围与模式不一致。')
    if not backup:
        require(not (root/'old-install-backup').exists() and not {'old-install-backup','old-log-clear'}.intersection(steps),
                '此会话已有旧安装备份或清空记录；不能改为无备份部署。')
    if installation_started(steps):
        receipt=root/'erase-consent.json'
        require(receipt.is_file(),'缺少原会话最终清空确认；不能接续写入。')
        c=load(receipt)
        require(c.get('mode','fresh')==mode and c.get('device_serial_sha256')==sha(serial.encode())
                and c.get('total_gib')==plan['total_gib'] and c.get('old_installation_backup_required',mode!='fresh') is backup,
                '原清空确认的设备、模式、容量或备份策略不匹配。')
    return backup

def wifi_persist(raw):
    # Actual nabu persist uses wlan0=<12 hex>. Retain the explicit Intf0
    # formats; never select an arbitrary hex string or another interface.
    text=raw.decode('ascii').strip()
    matches=re.findall(r'(?m)^(?:wlan0|Intf0(?:MacAddress)?)=([0-9A-Fa-f]{12})\s*$',text)
    require(len(matches)==1,'无法唯一解析 persist Wi-Fi 主接口地址（wlan0 / Intf0 / Intf0MacAddress）')
    return valid_mac(bytes.fromhex(matches[0]))
def valid_mac(value):
    require(len(value)==6 and any(value) and value!=b'\xff'*6 and not value[0]&1,'无效单播 MAC')
    return value
def bt_persist(raw):
    require(len(raw)==6,'本 nabu 配置只接受已验证的 6 字节 .bt_nv.bin 格式')
    return valid_mac(raw),raw[::-1]

def _confirm_yes(serial,total_gib,scope,prompt):
    try:answer=prompt(f'{scope}。设备 {serial}，iPadOS {total_gib} GiB。输入 yes 确认，直接回车取消：')
    except EOFError:answer=''
    require(answer.strip().lower()=='yes','未确认清空，没有写入。')
    return dict(device_serial_sha256=sha(serial.encode()),total_gib=total_gib,confirmed_at=time.time())

def confirm_erase(serial,total_gib,prompt=input):
    return _confirm_yes(serial,total_gib,'首次安装将清空 Android 应用、账号和文件',prompt)

def confirm_rebuild(serial,total_gib,mode,prompt=input):
    require(mode in ('reinstall','resize'),'Invalid rebuild mode')
    scope='清空 iPadOS 和 nabu_esp，保留 Android 数据及分区' if mode=='reinstall' else '清空 Android 与 iPadOS，按新容量重新划分并格式化'
    return dict(_confirm_yes(serial,total_gib,scope,prompt),mode=mode)


def kernel_data_uuid_policy(kernel,cfg,template):
    """Compare installation identity rules with the actual selected native kernel."""
    generic=b'NABU STORAGE ABI: APFS_UUID_ANY' in Path(kernel).read_bytes()
    if not generic:
        require(all(cfg['data'][key]==template['data'][key] for key in ('container_uuid','volume_uuid')),
                '所选旧内核要求固定 APFS Data UUID；当前安装使用独立 UUID，请使用 GPU365 或 STO360 通用内核。')
    return 'installation-specific' if generic else 'legacy-fixed'
