"""Recovery capabilities and readbacks. Use the installer binary even on resumed r3 sessions."""
from pathlib import Path
from usb_link import query,wait,WAIT_SECONDS,AdbDetached,RecoveryReplyLost,Pending,WrongLink,RemoteCommandError,active
import base64,contextlib,re,shlex,struct,subprocess,uuid
from core import require,digest,load,sha,GIB
BIN=Path(__file__).resolve().with_name('nabu-userdata-dm')
CHECKSUM='e1cc3857f368a0508d6521fecb48694d09837e1ac1ce1bf85939b835f4670ebc'
def shell_result(raw,token,environment='Recovery'):
    tag=b'\n'+token.encode()+b':'
    body,sep,tail=raw.rpartition(tag)
    ending=re.fullmatch(rb'[0-9]{1,3}(\r?\n)',tail)
    if not sep or not ending or (ending[1]==b'\r\n' and not body.endswith(b'\r')):
        from core import RecoveryReplyLost
        raise RecoveryReplyLost(environment+' ADB 返回不完整，不能将空输出当作成功；未重发命令')
    # Remove only the CR in the protocol delimiter when the trailer uses CRLF.
    # A binary payload ending in CR on an LF-only transport must remain intact.
    if ending[1]==b'\r\n':body=body[:-1]
    rc=int(tail)
    if rc:
        msg=body[-450:].decode(errors='replace').strip().splitlines()
        detail=next((v for v in reversed(msg) if v.isprintable() and len(v)<300),'')
        from usb_link import RemoteCommandError
        raise RemoteCommandError(environment,rc,detail)
    return body

def _ram_guard(boot):
    require(re.fullmatch('[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}',boot),'Recovery 启动标识无效')
    return ('set -e; test "$(cat /proc/sys/kernel/random/boot_id)" = '+boot+
            ' || { echo NABU_CHANGED_BOOT; exit 197; }; case "$(stat -f -c %T /tmp)" in tmpfs|ramfs|rootfs) ;; *) exit 78;; esac; ')

def _send_helper(d,boot,folder,data):
    # One shell owns the newly created private directory. Publish the name "helper" only
    # after a complete, verified transfer. This command cannot invoke a mapper operation.
    script=(_ram_guard(boot)+'command -v base64 >/dev/null; umask 077; mkdir -m 0700 '+folder+'; cd '+folder+
            "; trap 'if ! test -f helper; then rm -f incoming; rmdir "+folder+"; fi' EXIT; "+
            'dec=0; base64 -d >incoming || dec=$?; n=$(stat -c %s incoming); '
            'if test "$n" -lt '+str(len(data))+'; then echo NABU_RAM_SHORT; exit 75; fi; test "$dec" = 0; '
            'h=$(sha256sum incoming); test "${h%% *}" = '+CHECKSUM+
            ' || { echo "RAM helper digest mismatch"; exit 74; }; chmod 0700 incoming; mv incoming helper; echo NABU_RAM_READY')
    tag='NABU_RC_'+uuid.uuid4().hex
    outer='sh -c '+shlex.quote(script)+'; rc=$?; printf '+shlex.quote('\\n'+tag+':%d\\n')+' "$rc"'
    # Windows adb shell stdin treats 0x1a as EOF even with -T; send ASCII, then verify the decoded bytes.
    raw=d.run([d.adb,'-s',d.serial,'shell','-T',outer],timeout=40,stdin_bytes=base64.b64encode(data)+b'\n')
    # adb shell stdout can use CRLF on Windows. Only this textual acknowledgment is normalized.
    try:out=shell_result(raw.replace(b'\r\n',b'\n'),tag)
    except RemoteCommandError as e:
        if e.rc==197 and e.detail=='NABU_CHANGED_BOOT':raise WrongLink('暂存工具前 Recovery 已重启') from e
        if e.rc==75 and e.detail=='NABU_RAM_SHORT':raise RecoveryReplyLost('Recovery 临时工具传输不完整') from e
        raise
    if out.strip()!=b'NABU_RAM_READY':raise RecoveryReplyLost('Recovery 内存工具缺少完成标记')

def _discard_helper(d,boot,folder):
    # Cleanup is optional, boot-guarded and limited to these fixed names in our own tmpfs
    # directory. Its lost reply must never hold the caller at a device-write ticket.
    try:d._guarded(_ram_guard(boot)+'if test -d '+folder+'; then rm -f '+folder+'/incoming '+folder+'/helper; rmdir '+folder+'; fi',5)
    except (OSError,RuntimeError,subprocess.TimeoutExpired):pass

@contextlib.contextmanager
def with_helper(d,boot):
    require(d.recovery and d.pin and d.pin[-1]==boot,'尚未绑定本次 Recovery，不能准备临时工具')
    data=BIN.read_bytes();require(sha(data)==CHECKSUM,'包内 userdata 映射工具校验不符')
    def stage():
        active();d._before_action();folder='/tmp/nabu-udm-'+uuid.uuid4().hex
        try:_send_helper(d,boot,folder,data)
        except (WrongLink,AdbDetached,RecoveryReplyLost,subprocess.TimeoutExpired) as e:
            d._restore(e)  # Must validate the original serial, hardware, slot and boot.
            f=folder+'/helper'
            status=query(d,_ram_guard(boot)+'if test -f '+f+' && test -x '+f+'; then sha256sum '+f+'; else echo missing; fi')
            if status.split()==[CHECKSUM.encode(),f.encode()]:return folder
            require(status.strip()==b'missing','Recovery 内存中已发布的工具摘要不同')
            _discard_helper(d,boot,folder)
            raise Pending('仅重新准备已校验的内存工具，不重发任何设备写入') from e
        return folder
    folder=wait('Recovery 临时工具',stage)
    try:yield folder+'/helper'  # Consumer actions are NEVER inside the retry loop.
    finally:_discard_helper(d,boot,folder)

def capability(d,need_mapper):
    cmds=('twrp','dd','base64','blockdev','sha256sum','mount','umount','stat','grep','ls','readlink','cat','id','sync','mkdir','rmdir','rm','chmod','basename')
    rows=query(d,'set -e; for c in '+' '.join(cmds)+'; do command -v "$c" >/dev/null || { echo "missing tool: $c"; exit 127; }; echo "$c"; done').decode().splitlines()
    require(rows==list(cmds),'Recovery 必需工具核对不完整')
    fat=fat_tool(d)
    data_mkfs=None
    if need_mapper:
        # All five bundled nabu ramdisks declare /data as f2fs. Check the actual running
        # Recovery's data entry, including the alternate legacy TWRP column order.
        fstab=query(d,"""for f in /etc/twrp.fstab /etc/recovery.fstab; do if test -r "$f"; then grep -E '(^/data[[:space:]]|[[:space:]]/data[[:space:]])' "$f" || true; fi; done""").decode().splitlines()
        kinds=set()
        for line in fstab:
            p=line.split('#',1)[0].split()
            if len(p)>=3:
                if p[0]=='/data':kinds.add(p[1])
                if p[1]=='/data':kinds.add(p[2])
        require(bool(kinds) and kinds<={'ext4','f2fs'},'无法确认这份 Recovery 的 /data 文件系统类型，未写入')
        data_mkfs={}
        for k in sorted(kinds):
            choices=('make_f2fs','mkfs.f2fs') if k=='f2fs' else ('mke2fs','make_ext4fs','mkfs.ext4')
            val=query(d,'for c in '+' '.join(choices)+'; do if command -v "$c" >/dev/null; then echo "$c"; exit 0; fi; done; echo "missing /data formatter: '+k+'"; exit 127').decode().strip()
            require(val in choices,'Recovery 找不到与 /data 对应的格式化工具');data_mkfs[k]=val
        boot=query(d,'cat /proc/sys/kernel/random/boot_id').decode().strip()
        with with_helper(d,boot) as file:require(query(d,file+' --probe').strip()==b'NABU_DM_ABI 4','Recovery 映射工具或内核接口不可用')
    return {'fat':fat,'data_fs_tools':data_mkfs,'mapper_needed':need_mapper,'checked_commands':len(rows)}

def fat_tool(d):
    raw=query(d,'for x in mkfs.fat mkfs.vfat; do if command -v "$x" >/dev/null; then echo "$x"; exit 0; fi; done; echo "missing mkfs.fat/mkfs.vfat"; exit 127').decode().strip()
    require(raw in ('mkfs.fat','mkfs.vfat'),'Recovery 缺少兼容的 FAT32 格式化工具')
    return raw

def assert_unclaimed(d,block):
    require(block in ('sda35','sda36'),'只检查 nabu ESP 或系统分区')
    query(d,'set -e; h=$(ls -A /sys/class/block/'+block+'/holders); test -z "$h" || { echo "partition still held"; exit 71; }; '
        'v=$(cat /sys/class/block/'+block+'/dev); test -n "$v"; for p in /proc/self/mountinfo /proc/1/mountinfo; do '
        'if grep -qE "^[0-9]+ [0-9]+ $v " "$p"; then echo "partition mounted"; exit 71; else test "$?" = 1; fi; done')

def data_mount(d,userdata):
    require(re.fullmatch('sda[1-9][0-9]*',userdata),'userdata 节点无效')
    rows=[s.split() for s in query(d,'cat /proc/self/mountinfo').decode().splitlines()];match=[s for s in rows if len(s)>6 and s[4]=='/data']
    require(len(match)==1 and '-' in match[0],'/data 未唯一挂载');row=match[0];at=row.index('-');kind=row[at+1];dev=row[2]
    require(kind in ('ext4','f2fs') and re.fullmatch(r'[0-9]+:[0-9]+',dev),'挂载的 Data 不是支持的文件系统')
    target=query(d,'readlink -f /sys/dev/block/'+dev).decode().strip().rsplit('/',1)[-1]
    if target!=userdata:
        require(re.fullmatch(r'dm-[0-9]+',target) and query(d,'ls -1 /sys/class/block/'+target+'/slaves').decode().split()==[userdata],'/data 实际挂载设备不是规划的 userdata')
    return kind

def fat32_readback(raw,part_bytes):
    require(len(raw)==4096 and raw[510:512]==b'\x55\xaa' and raw[82:90]==b'FAT32   ' and raw[71:82].rstrip()==b'NABU_ESP','ESP FAT32 签名或卷标读回不一致')
    size=struct.unpack_from('<H',raw,11)[0];total=struct.unpack_from('<I',raw,32)[0];spc=raw[13]
    require(size in (512,1024,2048,4096) and spc and (spc&(spc-1))==0 and 0<=part_bytes-total*size<1<<20 and total>0,'ESP FAT32 容量读回不一致')
def esp_mount(d,mount):
    dev=query(d,'cat /sys/class/block/sda35/dev').decode().strip()
    require(re.fullmatch(r'[0-9]+:[0-9]+',dev),'ESP 设备号读取失败')
    rows=[x.split() for x in query(d,'cat /proc/self/mountinfo').decode().splitlines()]
    at=[r for r in rows if len(r)>6 and r[4]==mount]
    require(len(at)==1 and at[0][2]==dev and '-' in at[0] and at[0][at[0].index('-')+1]=='vfat','ESP 未挂载在规划的分区；不会向临时目录写入启动文件')
def format_output(b,log='format-data.log'):
    msg=b.decode(errors='replace')
    require(bool(msg.strip()) and not re.search(r'(?im)\b(?:failed|unable) to (?:format|wipe|create file system)|(?:mkfs(?:\.\w+)?|format(?:ting)?)\s+(?:failed|error)|error (?:formatting|wiping)|process ended with ERROR:\s*[1-9]',msg),'TWRP 报告格式化失败，详见 '+log+'；不会重发')
def verify_saved_backup(root,journal,plan):
    root=Path(root);s=journal.data['steps'];consent=load(root/'erase-consent.json');record=load(root/'old-install-backup/backup.json');clear=load(root/'old-install-backup/clearing.json')
    bound=sha(journal.data['serial'].encode())
    require(consent.get('mode')==plan['mode'] and consent.get('total_gib')==plan['total_gib'] and consent.get('device_serial_sha256')==record['device_serial_sha256']==bound,'接续时原机、原模式或容量确认不匹配')
    require(s['old-install-backup']['status']==s['old-log-clear']['status']=='done' and record==s['old-install-backup']['result'] and clear==s['old-log-clear']['result'] and clear['status']=='cleared-and-readback-verified' and clear['slot_state']=='FREE' and clear['bytes']==GIB and record['status']=='old-esp-and-full-log-backups-verified','旧备份／清空收据不完整；不能重做或继续')
    rows={r['file']:r for r in record['files']};require(len(rows)==len(record['files'])==2 and set(rows)=={'esp.img','runtime-tail.bin'},'旧备份清单异常')
    for name,size in (('esp.img',4*GIB),('runtime-tail.bin',GIB)):
        f=root/'old-install-backup'/name
        require(f.is_file() and f.stat().st_size==rows[name]['bytes']==size and digest(f)==rows[name]['sha256'],'原始完整备份缺失或已改变：'+name+'；不会重做或写入')
    print('原 5 GiB 主机备份及清空收据已验证，跳过已完成的备份与清空。',flush=True)
def format_ready(d,root,gpt,*,seconds=WAIT_SECONDS):
    """Wait for ueventd/partition capacities, before starting the destructive format journal."""
    import recovery_usb as u
    from usb_link import Pending,wait
    s=u.Session(d,root)
    want={r['name']:r for r in gpt.entries if r['name'] in ('userdata','nabu_esp','nabu_system')}
    require(len(want)==3 and want['nabu_esp']['index']==35 and want['nabu_system']['index']==36,'目标分区计划不完整')
    for row in want.values():require(type(row['index']) is int and row['index']>0,'目标分区编号无效')
    script='test "$(cat /proc/sys/kernel/random/boot_id)" = '+s.boot+'; '
    for label,row in want.items():
        path='/dev/block/by-name/'+label
        script+=('if test -b '+path+'; then p=$(readlink -f '+path+'); n=$(blockdev --getsize64 '+path+'); '
                 'base=$(cat /sys/class/block/$(basename "$p")/start); echo "'+label+' $p $n $base"; else echo "'+label+' pending"; fi; ')
    def check():
        rows=s.read(script+'true');require(len(rows)==3,'内核分区节点回读不完整');seen=set();ready=True
        for line in rows:
            fields=line.split();require(fields and fields[0] in want and fields[0] not in seen,'分区节点身份异常')
            label=fields[0];seen.add(label);r=want[label]
            if fields[1:]==['pending']:ready=False;continue
            require(len(fields)==4 and fields[1]=='/dev/block/sda'+str(r['index']) and fields[2].isdigit() and fields[3].isdigit(),'目标分区链接与计划不一致')
            ready&=int(fields[2])==(r['end']-r['start']+1)*4096 and int(fields[3])==r['start']*8
        if ready:return
        raise Pending('等待内核分区节点刷新；未开始格式化，不重写 GPT')
    return wait('分区节点就绪',check,seconds)
