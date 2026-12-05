"""Recovery-only GPT, filesystem and payload writes with durable receipts."""
from pathlib import Path
from usb_link import query, wait
import hashlib
import shlex
import struct
import time
import uuid
import sys
import re
import shutil
from core import require,load,save,sha,digest,GIB,MIB,read_number,read_required
from gpt_codec import read_gpt,GPT
import identity
import recovery_checks as checks

def get_gpt(device):
    path=query(device,'readlink -f /dev/block/by-name/userdata').decode().strip()
    require(re.fullmatch(r'/dev/block/sda[1-9][0-9]*',path),'userdata 不在 nabu 的 sda LUN')
    sector=read_number(device,'blockdev --getss /dev/block/sda')
    size=read_number(device,'blockdev --getsize64 /dev/block/sda')
    require(sector==4096 and size%sector==0,'Unsupported block geometry')
    gpt=read_gpt(lambda lba,n:device.read('/dev/block/sda',lba*sector,n*sector),sector,size//sector)
    users=[x for x in gpt.entries if x['name']=='userdata']
    require(len(users)==1 and path==f"/dev/block/sda{users[0]['index']}",'userdata 链接与 GPT 不一致')
    return gpt

def save_gpt(root,gpt,name):
    p=Path(root)/'gpt'/name;p.mkdir(parents=True,exist_ok=True)
    (p/'primary.bin').write_bytes(gpt.primary);(p/'backup.bin').write_bytes(gpt.backup)
    save(p/'report.json',dict(sector=gpt.sector,total_lba=gpt.total,entries=gpt.entries,
        primary_sha256=sha(gpt.primary),backup_sha256=sha(gpt.backup),backup_lba=gpt.total-1-gpt.h['blocks'],
        unused_entries_with_residual_bytes=gpt.unused_entries_with_residual_bytes))

def saved_gpt(root,name):
    p=Path(root)/'gpt'/name;r=load(p/'report.json')
    return GPT((p/'primary.bin').read_bytes(),(p/'backup.bin').read_bytes(),r['sector'],r['total_lba'])

def same_gpt(device,expected):
    actual=get_gpt(device)
    require(actual.primary==expected.primary and actual.backup==expected.backup,'设备 GPT 与此阶段的计划不同')

def boot_fingerprints(device):
    rows={}
    for stem in ('boot','vendor_boot','init_boot','recovery','xbl','xbl_config','abl','dtbo','vbmeta'):
        for slot in ('a','b'):
            name=f'{stem}_{slot}'
            raw=query(device,f'if test -b /dev/block/by-name/{name}; then sha256sum /dev/block/by-name/{name}; fi').split()
            if raw:rows[name]=raw[0].decode()
    require(rows,'没有引导分区指纹');return rows

def assert_recovery(device,root):
    device.recovery=True
    require(query(device,'getprop ro.twrp.version').strip(),'写入必须在已验证 TWRP 中')
    require(query(device,'getprop sys.boot_completed').strip()!=b'1','Android 运行中禁止写入')
    require(query(device,'getprop ro.product.device').strip()==b'nabu','Recovery 设备型号不同')
    serial=query(device,'getprop ro.serialno').decode().strip() or query(device,'getprop ro.boot.serialno').decode().strip()
    require(serial==load(Path(root)/'device/target/inventory.json')['hardware_serial'],'Recovery 硬件序号不同')
    require(read_number(device,'cat /sys/devices/soc0/serial_number')==load(Path(root)/'target-inputs/personalized/power-and-identity.json')['soc_identity']['serial_number'],'Recovery SoC 序号不同')

def offline_userdata(device,root):
    import recovery_usb
    recovery_usb.prepare(device,root,saved_gpt(root,'before'))

def prepare_rebuild_esp(device,root,table,phase):
    import esp_preflight
    expected=saved_gpt(root,table)
    assert_recovery(device,root);same_gpt(device,expected)
    checks.assert_unclaimed(device,'sda36')
    esp_preflight.prepare(device,root,expected,phase)


class Writer:
    def __init__(self,device,root):
        self.device=device;self.root=Path(root);self.remote='/tmp/nabu-deploy'
        device.shell('mkdir -p '+self.remote)
        self.chunk=self.root/'transfer-chunk.bin';self.progress=None
    def note(self,phase,path,offset,size,**kw):
        if self.progress:
            save(self.progress,dict(phase=phase,boot_id=self.device.pin[-1],path=path,offset=offset,bytes=size,**kw))
    def range_hash(self,path,offset,size):
        require(offset%4096==size%4096==0,'unaligned hash')
        raw=read_required(self.device,f'set -e; set -o pipefail; dd if={path} bs=4096 skip={offset//4096} count={size//4096} 2>/dev/null | sha256sum',timeout=1800).split()
        require(raw and re.fullmatch(b'[0-9a-f]{64}',raw[0]),'无效读回摘要');return raw[0].decode()
    def bytes(self,data,path,offset,limit):
        require(offset>=0 and offset%4096==0 and len(data)>0 and len(data)%4096==0 and offset+len(data)<=limit,'写入范围无效')
        self.chunk.write_bytes(data);remote=self.remote+'/chunk.bin'
        self.note('upload-started',path,offset,len(data),sha256=sha(data))
        self.device.adb_call('push',str(self.chunk),remote)
        require(query(self.device,'sha256sum '+remote).split()[0].decode()==sha(data),'上传分块校验失败')
        self.note('write-about-to-send',path,offset,len(data),sha256=sha(data))
        self.device.shell(f'set -e; dd if={remote} of={path} bs=4096 seek={offset//4096} count={len(data)//4096} conv=notrunc,fsync; sync',timeout=300)
        self.note('write-completed-awaiting-readback',path,offset,len(data),sha256=sha(data))
        require(self.range_hash(path,offset,len(data))==sha(data),'分块写入读回不一致')
        self.note('chunk-readback-verified',path,offset,len(data),sha256=sha(data))
    def file(self,source,path,offset,limit,expected=None,*,start_bytes=0):
        source=Path(source);size=source.stat().st_size;written=start_bytes
        require(0<=start_bytes<=size and start_bytes%(16*MIB)==0,'接续镜像边界无效')
        print(f'写入 {source.name}: {size/MIB:.1f} MiB',flush=True)
        with source.open('rb') as f:
            if start_bytes:
                f.seek(start_bytes);print(f'  已核对并跳过 {start_bytes//MIB} MiB，不重写该范围。',flush=True)
            while data:=f.read(16*MIB):
                self.bytes(data,path,offset+written,limit);written+=len(data)
                print(f'  {written*100//size}% ({written//MIB}/{size//MIB} MiB)',flush=True)
        result=self.range_hash(path,offset,size)
        require(result==(expected or digest(source)),'完整资源读回不一致')
        return dict(file=source.name,offset=offset,bytes=size,sha256=result)
    def zero(self,path,offset,size,limit):
        require(offset>=0 and offset%MIB==size%MIB==0 and offset+size<=limit,'零填充越界')
        print(f'初始化 {size/GIB:.1f} GiB 区域，等待设备写入完成…',flush=True)
        self.note('zero-about-to-send',path,offset,size)
        self.device.shell(f'dd if=/dev/zero of={path} bs=1048576 seek={offset//MIB} count={size//MIB} conv=notrunc,fsync',timeout=7200)
        self.note('zero-command-completed',path,offset,size)

def old_storage(root_header,partition_bytes):
    from nabu_storage_layout import Geometry
    require(root_header[:8]==b'SHNGROOT','旧 iPadOS 布局头不能识别；先核实原安装，不猜测日志边界')
    require(sha(root_header[:4064])==root_header[4064:].hex(),'旧布局头校验失败')
    if root_header[512:520]==b'NABUDYN2':
        part,system,data,logs,reserved=struct.unpack_from('<5Q',root_header,520)
        storage=Geometry(part,True)
        require(part==partition_bytes and system==10*GIB and data==storage.data_bytes and logs==storage.reserved_offset and reserved==GIB,
                '旧动态布局边界与实际分区不同')
    else:
        require(partition_bytes==60*GIB,'旧固定布局的系统分区不是 60GiB')
        storage=Geometry(partition_bytes,False)
    return storage

def backup_old_installation(device,root):
    """Save old ESP and all log bytes before either rebuild mode changes a partition."""
    root=Path(root);sys.path.insert(0,str(root/'tools'))
    from nabu_log_format import MANIFEST_MAGIC,SLOT_COUNT,SLOT_BYTES,parse_manifest
    from nabu_runtime_logs import recover
    assert_recovery(device,root);before=saved_gpt(root,'before');same_gpt(device,before)
    checks.assert_unclaimed(device,'sda35')
    system=next(e for e in before.entries if e['name']=='nabu_system')
    size=(system['end']-system['start']+1)*4096
    require(query(device,'readlink -f /dev/block/by-name/nabu_system').strip()==b'/dev/block/sda36','旧系统分区路径不同')
    require(read_number(device,'blockdev --getsize64 /dev/block/sda36')==size,'旧系统分区尺寸不同')
    header=device.read('/dev/block/sda36',0,4096);storage=old_storage(header,size)
    require(shutil.disk_usage(root).free>=6*GIB,'完整旧 ESP/日志备份还需要至少 6GiB 主机空闲空间')
    out=root/'old-install-backup';out.mkdir(exist_ok=False);(out/'root-header.bin').write_bytes(header)
    w=Writer(device,root);records=[]
    for name,path,offset,length in [('runtime-tail.bin','/dev/block/sda36',storage.reserved_offset,GIB),('esp.img','/dev/block/sda35',0,4*GIB)]:
        require(read_number(device,'blockdev --getsize64 '+path)>=offset+length,'备份范围超出原分区')
        output=out/name;h=hashlib.sha256()
        print(f'完整备份旧 {name}: {length//MIB} MiB',flush=True)
        with output.open('xb') as f:
            for at in range(0,length,16*MIB):
                data=device.read(path,offset+at,min(16*MIB,length-at));f.write(data);h.update(data)
                if (at+len(data))%(128*MIB)==0:print(f'  已备份 {(at+len(data))//MIB}/{length//MIB} MiB',flush=True)
        require(w.range_hash(path,offset,length)==h.hexdigest(),'旧资源备份与设备读回不同，禁止重建')
        records.append(dict(file=name,device=path,offset=offset,bytes=length,sha256=h.hexdigest()))
    runs=[];end_slot=0
    with (out/'runtime-tail.bin').open('rb') as f:
        for slot in range(SLOT_COUNT):
            if slot<end_slot:continue
            f.seek(slot*SLOT_BYTES);block=f.read(4096)
            if block[:8]!=MANIFEST_MAGIC:continue
            m=parse_manifest(block,expected_slot=slot,expected_geometry=storage)
            span=m['span'];end_slot=slot+span
            require(end_slot<=SLOT_COUNT,'旧日志范围越界')
            folder=out/f'run-slot-{slot:02}';folder.mkdir()
            raw=folder/f'slot-{slot:02}.bin';f.seek(slot*SLOT_BYTES)
            with raw.open('xb') as dest:
                remain=span*SLOT_BYTES
                while remain:
                    data=f.read(min(16*MIB,remain));require(data,'旧日志备份被截断');dest.write(data);remain-=len(data)
            decoded=recover(raw,folder,slot,None,span);save(folder/'report.json',decoded)
            runs.append(dict(slot=slot,span=span,run_uuid=m['run_uuid'],raw=str(raw.relative_to(out)),
                             bytes=span*SLOT_BYTES,complete=decoded.get('complete'),data_bytes=decoded.get('data_bytes')))
    result=dict(status='old-esp-and-full-log-backups-verified',files=records,runs=runs,
        storage_geometry=storage.record(),device_serial_sha256=sha(device.serial.encode()),cleared=False)
    save(out/'backup.json',result);return result

def clear_old_logs(device,root):
    root=Path(root);assert_recovery(device,root);same_gpt(device,saved_gpt(root,'before'))
    out=root/'old-install-backup';record=load(out/'backup.json')
    require(record['status']=='old-esp-and-full-log-backups-verified','旧日志尚未完整备份')
    row=next(x for x in record['files'] if x['file']=='runtime-tail.bin')
    require(digest(out/row['file'])==row['sha256'],'旧日志本地备份发生变化')
    w=Writer(device,root)
    require(w.range_hash(row['device'],row['offset'],row['bytes'])==row['sha256'],'旧日志在备份后变化；不清空')
    checks.assert_unclaimed(device,'sda35');checks.assert_unclaimed(device,'sda36')
    save(out/'clearing.json',dict(status='old-log-clear-about-to-start'))
    w.zero(row['device'],row['offset'],row['bytes'],row['offset']+row['bytes'])
    zero=hashlib.sha256();chunk=bytes(MIB)
    for _ in range(row['bytes']//MIB):zero.update(chunk)
    require(w.range_hash(row['device'],row['offset'],row['bytes'])==zero.hexdigest(),'旧日志清空读回失败')
    result=dict(status='cleared-and-readback-verified',all_old_log_bytes_saved=True,
        run_uuids=[r['run_uuid'] for r in record['runs']],bytes=row['bytes'],slot_state='FREE')
    save(out/'clearing.json',result);return result

def arm_gpt_write(device,root):
    root=Path(root);assert_recovery(device,root);old=saved_gpt(root,'before');new=saved_gpt(root,'after')
    import recovery_usb
    same_gpt(device,old);recovery_usb.recheck(device,root,old)
    writer=Writer(device,root);limit=old.total*4096
    at=(old.total-1-old.h['blocks'])*4096
    def commit():
        # Backup first; a failure leaves a journal requiring explicit recovery, never automatic replay.
        if any(e['name']=='nabu_esp' for e in old.entries):
            checks.assert_unclaimed(device,'sda35');checks.assert_unclaimed(device,'sda36')
        save(root/'gpt/write-progress.json',dict(stage='backup-about-to-write'))
        writer.bytes(new.backup,'/dev/block/sda',at,limit)
        save(root/'gpt/write-progress.json',dict(stage='backup-verified-primary-about-to-write'))
        writer.bytes(new.primary,'/dev/block/sda',0,limit)
        same_gpt(device,new)
        save(root/'gpt/write-progress.json',dict(stage='both-copies-readback-verified'))
        return dict(status='both-copies-readback-verified')
    return commit


def write_gpt(device,root):
    return arm_gpt_write(device,root)()

def prepare_android_format(device,root,new):
    import recovery_usb
    assert_recovery(device,root);same_gpt(device,new)
    recovery_usb.prepare(device,root,new,stage='format')
    import raw_data_format
    if raw_data_format.selected(root):
        raw_data_format.prepare_metadata(device,root,new)
        raw_data_format.preflight(device,root,new)

def changed_f2fs_header(head,previous):
    magic=bytes.fromhex('1020f5f2')
    require(len(head)==8192 and head[1024:1028]==head[5120:5124]==magic and sha(head)!=previous,
            '没有证实新 F2FS 的两个超级块，不格式化 ESP 或写入镜像')
    return sha(head)

def format_android_esp(device,root,*,previous_f2fs_header=None):
    root=Path(root);assert_recovery(device,root);new=saved_gpt(root,'after');same_gpt(device,new)
    usernum=next(e['index'] for e in new.entries if e['name']=='userdata')
    for name,num in [('userdata',usernum),('nabu_esp',35),('nabu_system',36)]:
        row=next(e for e in new.entries if e['index']==num)
        require(query(device,'readlink -f /dev/block/by-name/'+name).strip()==f'/dev/block/sda{num}'.encode(),'内核分区表未刷新')
        require(read_number(device,f'blockdev --getsize64 /dev/block/sda{num}')==(row['end']-row['start']+1)*4096,'分区大小未刷新')
    plan=load(root/'partition-plan.json');typ=None;extra={}
    # An ESP conflict must not first surface AFTER Android has been formatted.
    checks.assert_unclaimed(device,'sda35')
    if plan['format_android']:
        import recovery_usb
        recovery_usb.recheck(device,root,new,stage='format')
        log='format-after-busy.log' if previous_f2fs_header is not None else 'format-data.log'
        import raw_data_format
        if raw_data_format.selected(root):
            result=raw_data_format.run(device,root,new,log,previous_f2fs_header);typ='f2fs'
            extra.update(new_header_sha256=result['userdata_header_sha256'],metadata_header_sha256=result['metadata_header_sha256'],formatter='verified-recovery-native-tools')
        else:
            result=device.shell('twrp format data',timeout=900)
            (root/log).write_bytes(result)
            checks.format_output(result,log)
            device.shell('twrp mount /data')
            typ=checks.data_mount(device,f'sda{usernum}')
            device.shell('twrp unmount /data')
            if previous_f2fs_header is not None:
                require(typ=='f2fs','接续后没有读回 F2FS，不格式化 ESP')
                extra['new_header_sha256']=changed_f2fs_header(device.read(f'/dev/block/sda{usernum}',0,8192),previous_f2fs_header)
    checks.assert_unclaimed(device,'sda35');formatter=checks.fat_tool(device)
    device.shell(formatter+' -F 32 -n NABU_ESP /dev/block/sda35 && sync',timeout=120)
    checks.fat32_readback(device.read('/dev/block/sda35',0,4096),read_number(device,'blockdev --getsize64 /dev/block/sda35'))
    return dict(status='android-data-and-esp-formatted' if plan['format_android'] else 'esp-formatted-android-preserved',
        android_formatted=plan['format_android'],android_filesystem=typ,**extra)

def write_payloads(device,root,*,resume_prefix=None):
    root=Path(root);sys.path.insert(0,str(root/'tools'))
    from install_ipados_windows import root_header,validate_data
    from nabu_storage_layout import geometry
    from nabu_log_format import make_manifest,slot_offset,extent_bytes
    from nabu_runtime_logs import zero_suffix_sha256
    assert_recovery(device,root);same_gpt(device,saved_gpt(root,'after'));identity.verify(device,root)
    cfg=load(root/'configs/selected-layout.json');storage=geometry(cfg);target='/dev/block/sda36';limit=storage.partition_bytes
    require(read_number(device,'blockdev --getsize64 '+target)==limit,'system partition mismatch')
    checks.assert_unclaimed(device,'sda35');checks.assert_unclaimed(device,'sda36')
    bundle=load(root/'data-selected/data-image.json');validate_data(bundle,root/'data-selected',cfg,digest(root/'configs/selected-layout.json'))
    w=Writer(device,root);w.progress=root/('payload-resume-progress.json' if resume_prefix else 'payload-write-progress.json');rows=[]
    # First invalidate any old header; commit SHNGROOT only once OS, SystemOS and empty Data read back.
    if resume_prefix is None:w.bytes(b'NABUINIT'+bytes(4088),target,0,limit)
    else:
        import payload_resume
        payload_resume.verify_prefix(device,root,resume_prefix)
    for index,item in enumerate(cfg['system_windows']):
        if resume_prefix is not None and index<resume_prefix.get('source_index',0):
            rows.append(dict(file=item['filename'],offset=item['offset'],bytes=item['bytes'],sha256=item['sha256']));continue
        start=resume_prefix['prefix_bytes'] if resume_prefix is not None and index==resume_prefix.get('source_index',0) else 0
        rows.append(w.file(root/'system'/item['filename'],target,item['offset'],limit,item['sha256'],**({'start_bytes':start} if start else {})))
    w.zero(target,cfg['data']['offset'],cfg['data']['bytes'],limit)
    for e in bundle['extents']:w.file(root/'data-selected'/e['filename'],target,cfg['data']['offset']+e['offset'],limit,e['sha256'])
    require(w.range_hash(target,cfg['data']['offset'],cfg['data']['bytes'])==bundle['image_sha256'],'APFS Data 完整读回不一致')
    w.zero(target,storage.reserved_offset,GIB,limit)
    w.bytes(root_header(cfg),target,0,limit)
    kernel=root/'output/chain/EFI/Nabu16/Payloads/kernel.macho';run_uuid=uuid.uuid4().hex
    header=make_manifest(1,bytes.fromhex(run_uuid),digest(kernel),int(time.time()),8,storage)
    offset=slot_offset(1,storage);size=extent_bytes(1,8)
    w.bytes(header,target,offset,limit)
    whole=w.range_hash(target,offset,size);require(whole==zero_suffix_sha256(header,size),'新日志预留读回失败')
    receipt=dict(status='prepared-and-readback-verified',slot=1,span=8,slot_bytes=size,slot_offset=offset,
        format_version=storage.manifest_version(8),storage_geometry=storage.record(),run_uuid=run_uuid,
        kernel_sha256=digest(kernel),manifest_sha256=sha(header),prepared_slot_sha256=whole,
        device_serial_sha256=sha(device.serial.encode()),created_in_recovery=True)
    save(root/'output/preparation.json',receipt)
    save(root/'output/installation.json',dict(status='installed-and-readback-verified',system_windows=rows,
        layout=cfg['id'],data_image_sha256=bundle['image_sha256'],device_tested=False))
    return dict(status='installed-and-readback-verified',log=receipt)

def write_esp(device,root):
    root=Path(root);assert_recovery(device,root);same_gpt(device,saved_gpt(root,'after'))
    identity.verify(device,root);manifest=load(root/'output/chain-manifest.json');mount='/tmp/nabu-esp-'+uuid.uuid4().hex
    from daily_boot import prepare_esp_menu
    rows,overrides=prepare_esp_menu(root,manifest)
    checks.assert_unclaimed(device,'sda35')
    dev=query(device,'cat /sys/class/block/sda35/dev').decode().strip();require(re.fullmatch(r'[0-9]+:[0-9]+',dev),'ESP 设备号异常')
    view='awk -v p='+mount+' -v d='+dev+' '+shlex.quote('$3==d || $5==p || index($5,p"/")==1 {print}')
    owned=device.shell('set -e; test "$(stat -f -c %T /tmp)" = tmpfs; mkdir -m 0700 '+mount+'; mount -t vfat -o rw,nosuid,nodev,noexec /dev/block/sda35 '+mount+'; '+view+' /proc/self/mountinfo').decode().strip()
    fields=owned.split()
    require(len(owned.splitlines())==1 and len(fields)>=10 and fields[2:5]==[dev,'/',mount]
            and {'rw','nosuid','nodev','noexec'}<=set(fields[5].split(',')) and ' - vfat /dev/block/sda35 ' in owned
            and 'rw' in fields[-1].split(','),
            '没有唯一的 ESP 写入挂载记录')
    held='set -e; for v in /proc/self/mountinfo /proc/1/mountinfo; do actual=$('+view+' "$v"); test "$actual" = '+shlex.quote(owned)+' || { echo "ESP mount changed"; exit 71; }; done; '
    try:
        for row in rows:
            source=overrides.get(row['path'],root/'output/chain'/row['path']);require(digest(source)==row['sha256'],'本地链被修改')
            remote=mount+'/'+row['path'];device.shell(held+'mkdir -p '+shlex.quote(str(Path(remote).parent).replace('\\','/')))
            device.adb_call('push',str(source),remote)
            require(query(device,held+'sha256sum '+shlex.quote(remote)).split()[0].decode()==row['sha256'],'ESP 文件读回不一致')
        device.shell(held+'sync')
    finally:
        device.shell(held+'umount '+mount+'; rmdir '+mount)
        checks.assert_unclaimed(device,'sda35')
    require(boot_fingerprints(device)==load(root/'device/boot-fingerprints.json'),'Android 引导分区变化')
    save(root/'output/deployment.json',dict(status='deployed-and-readback-verified',files=rows,
        preparation=load(root/'output/preparation.json'),android_boot_partitions_unchanged=True))
    return dict(status='deployed-and-readback-verified')

def verify_log_before_boot(device,root):
    root=Path(root);sys.path.insert(0,str(root/'tools'))
    from nabu_runtime_logs import checked_receipt
    r=checked_receipt(root/'output/preparation.json');w=Writer(device,root)
    require(w.range_hash('/dev/block/sda36',r['slot_offset'],r['slot_bytes'])==r['prepared_slot_sha256'],
            '预留日志已使用或已变化；禁止重复启动。')
    return r

def collect(device,root):
    """Recover the exact run extent after manual return; clear only after backup verification."""
    root=Path(root);sys.path.insert(0,str(root/'tools'))
    from nabu_runtime_logs import checked_receipt,recover
    if device.mode()=='recovery':
        device.wait_recovery();assert_recovery(device,root)
    else:device.wait_android()
    same_gpt(device,saved_gpt(root,'after'))
    require(boot_fingerprints(device)==load(root/'device/boot-fingerprints.json'),'Android 引导分区变化')
    r=checked_receipt(root/'output/preparation.json')
    require(r['device_serial_sha256']==sha(device.serial.encode()),'日志收据属于其他设备')
    out=root/'output/runtime-log';out.mkdir(exist_ok=False)
    raw=out/'slot-01.bin';h=hashlib.sha256();size=r['slot_bytes'];offset=r['slot_offset']
    save(out/'collection.json',dict(status='reading',run_uuid=r['run_uuid'],bytes_read=0))
    with raw.open('xb') as f:
        for at in range(0,size,16*MIB):
            data=device.read('/dev/block/sda36',offset+at,min(16*MIB,size-at));f.write(data);h.update(data)
    w=Writer(device,root)
    require(w.range_hash('/dev/block/sda36',offset,size)==h.hexdigest(),'设备日志与完整备份不同；没有清空')
    decoded=recover(raw,out,1,r,8)
    save(out/'report.json',decoded)
    save(out/'collection.json',dict(status='snapshot-collected',run_uuid=r['run_uuid'],bytes_read=size,
        raw_sha256=h.hexdigest(),extent_cleared=False))
    # Recovery clears only the exact already-backed-up span, not the whole reserved tail.
    checks.assert_unclaimed(device,'sda36')
    require(w.range_hash('/dev/block/sda36',offset,size)==h.hexdigest(),'日志在清空前变化；停止')
    save(out/'clearing.json',dict(status='clear-about-to-start',run_uuid=r['run_uuid']))
    w.zero('/dev/block/sda36',offset,size,read_number(device,'blockdev --getsize64 /dev/block/sda36'))
    zero=hashlib.sha256();chunk=bytes(MIB)
    for _ in range(size//MIB):zero.update(chunk)
    require(w.range_hash('/dev/block/sda36',offset,size)==zero.hexdigest(),'日志清空读回失败')
    save(out/'clearing.json',dict(status='cleared-and-readback-verified',run_uuid=r['run_uuid']))
    result=dict(status='collected-and-cleared-FREE',raw=str(raw),bytes=size,
        valid_data_bytes=decoded.get('data_bytes'),sealed=decoded.get('complete'),run_uuid=r['run_uuid'])
    save(root/'output/recovery.json',result);return result
