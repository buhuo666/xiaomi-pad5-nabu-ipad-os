"""Bound raw F2FS formatting for the packaged V-4 Recovery whose decrypted path cache can go stale."""
from pathlib import Path
import re,shlex,struct,uuid
from core import load,save,require,sha,read_number
from usb_link import query
import recovery_usb

IMAGE='bcba6f055abceaa5bce51e63a8898e4e744ddb00207f8aee4df4a90e26305485'
FILES={
 '/etc/recovery.fstab':'7f0fc4812d279828f3622ef24d7370458bc98845222c429dea5790796c1cea64',
 '/system/bin/recovery':'848afc69c6870cae1a1d75c7fbf1ed15ede96c214d0a57f9d8efb1afc3dffaf3',
 '/system/bin/make_f2fs':'5c32404ca496590fd4fada7c1b0adc9b1933b7b2bbc73f83cc69f7b3b59afe58',
 '/system/bin/sload_f2fs':'e96fa36d0f781eac5585900a311b1920c2cb808d27a8b3453043b1c6d689e259',
 '/system/bin/mke2fs':'83d16b5178df740c0af0a2a4adfdaa82dcb2fee568425e097456bb90bfd129f0',
 '/system/bin/e2fsdroid':'a00932447c76b88c735d7586eb316c0879d9f60cee4d2a76516af8c4d0ea7c33',
 '/system/etc/mke2fs.conf':'ad58a58dcdd24d85055814ca9cac67db89d4e67c434e96774bdce0d0a007d067',
 '/system/etc/twrp.flags':'375e04122db80b3f72cddcdc945154e13eccc175f238b845185dec31e3cdafdc',
 '/file_contexts':'e08ebdb737241c4a7bd17701a2b918150d563b51348d9896d3f28126aa933de1',
}
def selected(root):
    p=Path(root)/'recovery-selection.json'
    return p.is_file() and load(p).get('sha256')==IMAGE

def targets(gpt):
    result={}
    require(gpt.sector==4096,'原生格式化只支持 4096 字节块')
    for name in ('userdata','metadata'):
        found=[e for e in gpt.entries if e['name']==name]
        require(len(found)==1,'无法唯一确定 '+name)
        e=found[0];require(type(e['index']) is int and 0<e['index']<35,'目标分区编号异常')
        result[name]=dict(path='/dev/block/sda'+str(e['index']),start=e['start']*8,bytes=(e['end']-e['start']+1)*4096)
    require(result['metadata']['bytes']==16<<20 and result['userdata']['bytes']>=16<<30,'目标布局不属于已验证的 nabu 格式化范围')
    require(result['metadata']['path']!=result['userdata']['path'],'目标节点重复')
    return result

def guard(spec,allow_metadata_mount=False):
    s='set -eu; '
    for name,row in spec.items():
        node=row['path'];block=node.rsplit('/',1)[1]
        s+='test "$(readlink -f /dev/block/by-name/'+name+')" = '+node+'; '
        s+='test "$(blockdev --getsize64 '+node+')" = '+str(row['bytes'])+'; '
        s+='test "$(blockdev --getss '+node+')" = 4096; '
        s+='test "$(cat /sys/class/block/'+block+'/start)" = '+str(row['start'])+'; '
        s+='h=$(ls -A /sys/class/block/'+block+'/holders); test -z "$h"; '
        s+='dev=$(cat /sys/class/block/'+block+'/dev); test -n "$dev"; '
        if not (name=='metadata' and allow_metadata_mount):
            s+='for m in /proc/self/mountinfo /proc/1/mountinfo; do if grep -qE "^[0-9]+ [0-9]+ $dev " "$m"; then echo "format target mounted"; exit 71; else test "$?" = 1; fi; done; '
    return s

def prepare_metadata(d,root,gpt):
    spec=targets(gpt);m=spec['metadata'];block=m['path'].rsplit('/',1)[1]
    cmd=guard(spec,True)+'dev=$(cat /sys/class/block/'+block+'/dev); '
    view='awk -v d="$dev" '+shlex.quote('$3==d || $5=="/metadata" || index($5,"/metadata/")==1 {print}')
    cmd+='a=$('+view+' /proc/self/mountinfo); b=$('+view+' /proc/1/mountinfo); test "$a" = "$b"; printf "%s\n" "$a"; echo END'
    rows=query(d,cmd).decode().splitlines();require(rows and rows[-1]=='END','metadata 挂载回复不完整')
    rows=[x for x in rows[:-1] if x]
    if not rows:return
    require(len(rows)==1 and ' - ext4 ' in rows[0],'metadata 有额外挂载，不能格式化')
    fields=rows[0].split();require(fields[3:5]==['/','/metadata'] and fields[-2] in (m['path'],'/dev/block/by-name/metadata','/dev/block/bootdevice/by-name/metadata'),'metadata 不是原分区的直接挂载')
    path=Path(root)/'metadata-offline.json';require(not path.exists(),'metadata 已请求卸载但仍挂载；不会重发')
    save(path,dict(status='unmount-started',boot_id=d.pin[-1],row=rows[0]))
    d.shell(guard(spec,True)+'dev=$(cat /sys/class/block/'+block+'/dev); a=$('+view+' /proc/self/mountinfo); test "$a" = '+shlex.quote(rows[0])+'; umount /metadata',timeout=30)
    require(query(d,guard(spec)+'echo READY').strip()==b'READY','metadata 未确认卸载')
    save(path,dict(status='unmounted',boot_id=d.pin[-1]))

def preflight(d,root,gpt):
    require(selected(root) and d.recovery and d.pin,'未绑定受支持的原生格式化 Recovery')
    spec=targets(gpt);cmd=guard(spec)
    for file,h in FILES.items():
        cmd+='v=$(sha256sum '+file+'); test "\u0024{v%% *}" = '+h+'; '
    cmd+='test -z "$(getprop external_storage.casefold.enabled)" || test "$(getprop external_storage.casefold.enabled)" = false; echo FORMAT_INPUTS_OK'
    require(query(d,cmd).strip()==b'FORMAT_INPUTS_OK','Recovery 格式化工具、fstab 或分区与受检版本不符')
    return spec

def merge_idle(raw):
    # AOSP misc_virtual_ab_message at misc + 32 KiB. Unknown/active states stop.
    require(len(raw)==4096 and raw[0] in (1,2) and struct.unpack_from('<I',raw,1)[0]==0x56740ab0
            and raw[5]==0,'无法确认 OTA 快照处于 NONE；不能清空 userdata/metadata')

def readonly_check(d,spec,name,typ,opts,extra=''):
    path=spec[name]['path'];point='/tmp/nabu-fs-check-'+uuid.uuid4().hex+'-'+name
    cmd=guard(spec)+'test "$(stat -f -c %T /tmp)" = tmpfs; mkdir '+point+'; mounted=0; '
    cmd+='cleanup() { if test "$mounted" = 1; then umount '+point+' || return 1; fi; rmdir '+point+'; }; '
    cmd+='stage=mount; '
    cmd+="trap 'rc=$?; trap - EXIT; if test \"$rc\" != 0; then echo \"NABU_FS_CHECK_FAILED: "+name+":$stage rc=$rc\"; fi; cleanup || { echo \"NABU_FS_CHECK_FAILED: "+name+":cleanup\"; exit 77; }; exit \"$rc\"' EXIT; "
    cmd+='mount -t '+typ+' -o ro,'+opts+' '+path+' '+point+'; mounted=1; '
    cmd+='stage=mount-identity; dev=$(cat /sys/class/block/'+path.rsplit('/',1)[1]+'/dev); '
    cmd+='awk -v p='+point+' -v d="$dev" '+shlex.quote('$5==p {n++; if($3==d && $6 ~ /(^|,)ro(,|$)/) for(i=7;i<=NF;i++)if($i=="-" && $(i+1)=="'+typ+'")ok=1} END{exit !(n==1 && ok)}')+' /proc/self/mountinfo; '
    cmd+='stage=directory-read; ls -A '+point+' >/dev/null; stage=content-check; '+extra.replace('@MOUNT@',point)+'echo FILESYSTEM_OK'
    require(d.shell(cmd,timeout=120).strip()==b'FILESYSTEM_OK','文件系统只读挂载检查失败')
    require(query(d,guard(spec)+'echo UNMOUNTED').strip()==b'UNMOUNTED','验证挂载没有正常退出')

def snapshot_idle(d,gpt,spec):
    found=[e for e in gpt.entries if e['name']=='misc']
    require(len(found)==1 and 0<found[0]['index']<35 and (found[0]['end']-found[0]['start']+1)*4096>=36864,
            '无法确定 OTA 状态所在 misc 分区')
    path='/dev/block/sda'+str(found[0]['index'])
    require(query(d,'readlink -f /dev/block/by-name/misc').strip()==path.encode(),'misc 节点不匹配')
    merge_idle(d.read(path,32768,4096))
    # An update initiated before a slot switch can still have merge_status NONE.
    # AOSP writes "1" to allow-forward-merge and tests existence, not emptiness.
    # The flag alone is not update state; other OTA files still block this path.
    extra='test ! -L @MOUNT@/ota; if test -d @MOUNT@/ota; then '
    extra+='v=$(find @MOUNT@/ota ! -type d ! -path @MOUNT@/ota/allow-forward-merge); test -z "$v"; '
    extra+='test ! -L @MOUNT@/ota/allow-forward-merge; '
    extra+='if test -e @MOUNT@/ota/allow-forward-merge; then test -f @MOUNT@/ota/allow-forward-merge; fi; fi; '
    readonly_check(d,spec,'metadata','ext4','noload',extra)

def check_headers(data,metadata,prior):
    require(len(data)==8192 and data[1024:1028]==data[5120:5124]==bytes.fromhex('1020f5f2')
            and sha(data)!=prior,'新 F2FS 双超级块未通过读回')
    require(len(metadata)==4096 and metadata[1080:1082]==b'\x53\xef'
            and struct.unpack_from('<I',metadata,1048)[0]==2,'metadata EXT4 超级块未通过读回')
    return dict(userdata_header_sha256=sha(data),metadata_header_sha256=sha(metadata))

def run(d,root,gpt,log_name,previous_header=None):
    root=Path(root);progress=root/'raw-format-progress.json'
    require(not progress.exists(),'原生格式化已有步骤记录；禁止自动重试')
    require(not (root/log_name).exists(),'新格式化日志已存在，不能覆盖')
    check=dict(boot_id=d.pin[-1],formatter_commands_sent=0,status='checking')
    path=root/'format-precheck.json'
    def checking(stage,fn):
        check.update(stage=stage);save(path,check)
        try:return fn()
        except BaseException as e:
            check.update(status='failed',error=str(e));save(path,check)
            raise RuntimeError('格式化前检查 ['+stage+'] 未通过；尚未发送格式化命令：'+str(e)) from e
    spec=checking('tools-and-targets',lambda:preflight(d,root,gpt))
    checking('userdata-offline',lambda:recovery_usb.recheck(d,root,gpt,stage='format'))
    before=checking('userdata-read',lambda:sha(d.read(spec['userdata']['path'],0,8192)))
    if previous_header is not None:require(before==previous_header,'格式化前 userdata 已变化')
    checking('ota-snapshot',lambda:snapshot_idle(d,gpt,spec))
    check.update(status='verified');save(path,check)
    receipt=dict(boot_id=d.pin[-1],targets=spec,previous_header_sha256=before,steps={})
    save(progress,receipt);log=root/log_name
    require(not log.exists(),'新格式化日志已存在，不能覆盖')
    log.write_bytes(b'')
    def action(name,command):
        require(name not in receipt['steps'],'格式化命令不能重复')
        receipt['steps'][name]={'status':'started'};save(progress,receipt)
        try:
            output=d.shell(guard(spec)+command,timeout=900)
            with log.open('ab') as f:f.write(('STEP '+name+'\n').encode()+output+b'\n')
        except BaseException as e:
            receipt['steps'][name].update(status='unconfirmed',error=str(e));save(progress,receipt)
            with log.open('ab') as f:f.write(('STEP '+name+' ERROR '+str(e)+'\n').encode('utf8'))
            raise
        receipt['steps'][name]['status']='done';save(progress,receipt)
    size=(spec['userdata']['bytes']-16384)//4096
    action('userdata-f2fs','/system/bin/make_f2fs -g android -O project_quota,extra_attr '+spec['userdata']['path']+' '+str(size))
    action('userdata-seed','/system/bin/sload_f2fs -t /data '+spec['userdata']['path'])
    action('metadata-ext4','MKE2FS_CONFIG=/system/etc/mke2fs.conf /system/bin/mke2fs -t ext4 -b 4096 -I 512 -m 0 -L metadata -F '+spec['metadata']['path']+' 4096')
    action('metadata-contexts','/system/bin/e2fsdroid -e -S /file_contexts -a /metadata '+spec['metadata']['path']+' && sync')
    # Private read-only mounts, not the Recovery daemon's stale /data alias.
    readonly_check(d,spec,'userdata','f2fs','norecovery')
    readonly_check(d,spec,'metadata','ext4','noload','test ! -e @MOUNT@/vold; ')
    checked=check_headers(d.read(spec['userdata']['path'],0,8192),d.read(spec['metadata']['path'],0,4096),before)
    receipt.update(status='formatted-and-readback-verified',**checked);save(progress,receipt)
    return checked

