"""Explicit single-attempt recovery for supported TWRP refusals before formatting."""
from pathlib import Path
import json, os, re, sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from core import Journal,Transport,require,load,save,digest,sha
from usb_link import query
import deploy, recovery_checks, recovery_usb

STEP='format-after-busy'
ERROR='TWRP 报告格式化失败，详见 format-data.log；不会重发'
SCOPE='清空 Android userdata、metadata 加密状态及 ESP，随后继续原会话写入 iPadOS'
REPAIR_BOOT='format-repair-enter'
R17_RAW_SHA='9a42b2d45cec4b366f3aad5fdcb83669cc037a7b884ef40e98e982a5a378047a'

def precheck_evidence(root,row):
    path=root/'format-precheck-refusal.json';require(path.is_file(),'需要原格式化前检查的独立证据，不能仅凭退出码接续')
    rec=load(path)
    require(rec['kind']=='r17-ota-precheck' and rec['failure_sha256']==sha(json.dumps(row,sort_keys=True).encode())
            and rec['implementation_sha256']==R17_RAW_SHA and rec['formatter_commands_sent']==0
            and rec['cause']=='nonempty-allow-forward-merge','格式化前拒绝证据不匹配')
    return rec

def saved_refusal(root,j):
    path=root/'format-refusal-evidence.json'
    require(path.is_file(),'重启后需要原失败时采集的拒绝证据；不能自动认定旧格式化没有执行')
    rec=load(path);require(rec['binding']==binding(root,j) and rec['kind']=='missing-block-node',
                         '失败证据与原会话不匹配')
    offline=load(root/'userdata-format-offline.json')
    require(offline['stage']=='verified-offline' and offline['boot_id']==rec['binding']['boot_id']
            and offline['userdata']==rec['binding']['userdata'],'原失败前的 userdata 离线证据不匹配')
    require(confirm_missing_output(rec['recovery_log_excerpt'].encode(),(root/'format-data.log').read_bytes(),
                                   rec['binding']['userdata'])==rec['proof'],'失败证据校验不同')
    return rec

def repair_boot_note(root,j):
    step=j.data['steps'].get(REPAIR_BOOT)
    if not step:return None
    note=load(root/'recovery-usb'/REPAIR_BOOT)
    require(step['status']=='done' and step['result']['recovery_verified'] is True and note['phase']=='verified' and
            note['boot_id']==step['result']['boot_id'] and note['image_sha256']==load(root/'recovery-selection.json')['sha256'],
            '接续 Recovery 曾启动但核对未完成；不重复启动')
    return note

def review_android(root,j,d):
    untouched(root,j)
    require(REPAIR_BOOT not in j.data['steps'],'已有接续启动记录，不重复进入 Recovery')
    rec=saved_refusal(root,j)
    import raw_data_format
    require(raw_data_format.selected(root),'只支持已核对的 V-4 Recovery 旧路径故障')
    d.wait_android();deploy.same_gpt(d,deploy.saved_gpt(root,'after'))
    require(deploy.boot_fingerprints(d)==load(root/'device/boot-fingerprints.json'),'Android 引导与原记录不同')
    return rec

def enter_for_repair(root,j,d,prompt=input):
    import raw_data_format,main
    review_android(root,j,d)
    if prompt('已确认原格式化在调用工具前被拒绝。输入 yes 临时进入原 Recovery；随后还需确认清空：').strip().lower()!='yes':
        raise RuntimeError('未确认，未切换设备模式')
    image=root/load(root/'recovery-selection.json')['path'];require(digest(image)==raw_data_format.IMAGE,'Recovery 文件摘要不匹配')
    saved_refusal(root,j);deploy.same_gpt(d,deploy.saved_gpt(root,'after'))
    def once():
        d.adb_call('reboot','bootloader',timeout=30)
        inv=load(root/'device/target/inventory.json');d.wait_fastboot(inv['properties']['ro.boot.slot_suffix'])
        row=dict(image_sha256=raw_data_format.IMAGE,phase='about-to-send-boot',previous_boot=d.previous_boot)
        note=root/'recovery-usb'/REPAIR_BOOT;save(note,row)
        reply=d.fb('boot',image,timeout=120);(root/'format-repair-boot.log').write_text(reply or 'No reply; inspect original command outcome',encoding='utf8')
        row.update(phase='checking-environment',boot_id=d.wait_recovery());save(note,row)
        result=main.verify_recovery_environment(d,root,image)
        deploy.same_gpt(d,deploy.saved_gpt(root,'after'))
        row['phase']='verified';save(note,row);return result
    j.step(REPAIR_BOOT,once,destructive=True)
def binding(root,j):
    s=j.data['steps'];p=load(root/'partition-plan.json');c=load(root/'erase-consent.json')
    mode=j.data['install_mode'];serial=j.data['serial']
    require(j.data['profile_name'] in ('GPU365','hackios010') and mode in ('fresh','resize') and s['plan']['status']=='done' and
            s['plan']['result']==p and p['mode']==mode and p['format_android'] is True and p['changes_gpt'] is True,
            '只能处理原清空 Android 的分区计划')
    require(c.get('mode')==mode and c['total_gib']==p['total_gib'] and c['device_serial_sha256']==sha(serial.encode()) and
            c.get('old_installation_backup_required') is p.get('previous_logs_must_be_backed_up') is False,
            '原设备、容量或无备份清空收据不匹配')
    require(s['write-gpt']['status']=='done' and s['write-gpt']['result']['status']=='both-copies-readback-verified'
            and load(root/'gpt/write-progress.json')['stage']=='both-copies-readback-verified','GPT 没有完整读回收据')
    refresh=s['recovery-refresh'];note=load(root/'recovery-usb/recovery-refresh')
    require(refresh['status']=='done' and refresh['result']['recovery_verified'] is True and note['phase']=='verified'
            and refresh['result']['boot_id']==note['boot_id'] and re.fullmatch(r'[a-f0-9-]{36}',note['boot_id'])
            and note['image_sha256']==load(root/'recovery-selection.json')['sha256'],'原刷新 Recovery 身份不完整')
    row=s['format']
    precheck=row.get('error')=='Recovery 命令退出码 1' and (root/'format-precheck-refusal.json').is_file()
    require(row['status']=='failed' and row.get('destructive') is True and (row.get('error')==ERROR or precheck),
            '只处理有明确 TWRP 失败输出的原会话')
    extra={}
    if precheck:
        rec=precheck_evidence(root,row)
        require(rec['boot_id']==note['boot_id'] and rec['plan_sha256']==digest(root/'partition-plan.json')
                and rec['gpt_primary_sha256']==digest(root/'gpt/after/primary.bin')
                and rec['gpt_backup_sha256']==digest(root/'gpt/after/backup.bin'),'拒绝证据的 Recovery、GPT 或方案不同')
        extra['refusal_kind']='r17-ota-precheck'
    return dict(boot_id=note['boot_id'],device_sha256=c['device_serial_sha256'],userdata='sda'+str(p['userdata_number']),
                total_gib=p['total_gib'],plan_sha256=digest(root/'partition-plan.json'),consent_sha256=digest(root/'erase-consent.json'),
                failure_sha256=sha(json.dumps(row,sort_keys=True).encode()),original_log_sha256=digest(root/('format-precheck-refusal.json' if precheck else 'format-data.log')),
                gpt_primary_sha256=digest(root/'gpt/after/primary.bin'),gpt_backup_sha256=digest(root/'gpt/after/backup.bin'),**extra)

def recovered_format(root,j):
    s=j.data['steps'];old=s.get('format');r=s.get(STEP)
    if not r and (not old or old['status']=='done'):return False
    require(r and r['status']=='done','原格式化未完成，不能自动重试。已知占用或旧映射路径故障可用「接续格式化失败.cmd」核对。')
    v=r['result'];require(v['binding']==binding(root,j) and v['android_formatted'] is True and
            v['status']=='android-data-and-esp-formatted' and v['android_filesystem']=='f2fs'
            and v['new_header_sha256']!=v['before_header_sha256'] and v['new_log_sha256']==digest(root/'format-after-busy.log')
            and v==load(root/'format-after-busy-result.json'),'接续格式化完成收据不匹配')
    return True

def confirm_busy_output(raw,local,name):
    require(re.fullmatch(r'sda[1-9][0-9]*',name),'userdata 名称不正确')
    lines=[x.strip() for x in raw.decode(errors='replace').splitlines() if x.strip()]
    host=[x.strip() for x in local.decode(errors='replace').splitlines() if x.strip()]
    marker="I:Command 'format data' received";start='I:make_f2fs command: '
    require(len(host)==4 and host[1:]==['Unable to wipe Data.','Unable to format to remove encryption.','Done processing script file']
            and lines.count(marker)==1,'没有唯一的原 TWRP 格式化失败记录')
    failed=host[0];path='/dev/block/'+name
    require(re.fullmatch(re.escape('/system/bin/make_f2fs -g android -O project_quota,extra_attr '+path)+r' [1-9][0-9]*'+
            re.escape(' && sload_f2fs -t /data '+path+' process ended with ERROR: 255'),failed),'原格式化命令、返回值或设备不匹配')
    cmd=failed.rsplit(' process ended',1)[0];mark=start+cmd
    segment=lines[lines.index(marker):]
    require(segment.count(mark)==1 and segment.count(failed)==1 and segment.count('Error: In use by the system!')==1,
            '缺少同次同目标 F2FS 占用拒绝；不会补做格式化')
    a=segment.index(mark);b=segment.index(failed)
    require(a<b and segment[a+1:b]==['F2FS-tools: mkfs.f2fs Ver: 1.14.0 (2020-08-24)','Info: Disable heap-based policy',
            'Info: Debug level = 1','Info: Trim is enabled','Info: Set conf for android','Info: Enable Project quota','Error: In use by the system!'],
            '格式化器有其他输出，不能认定在占用检查即退出')
    # Any subsequent GUI action or second format invalidates this narrowly supported case.
    require(segment[b:]==[failed,*host[1:3],"I:Can't probe device "+path,"I:Unable to mount '/data'",
            "I:Actual block device: '"+path+"', current file system: 'f2fs'",host[3],
            'I:Done reading ORS command from command line','I:operation_end - status=0',"I:Set page: 'main2'"],
            '原失败后还有其他操作或日志不完整；保持现场')
    return sha('\n'.join(segment[a:]).encode())

def confirm_missing_output(raw,local,name):
    require(re.fullmatch(r'sda[1-9][0-9]*',name),'userdata 节点无效')
    require(local.replace(b'\r\n',b'\n').strip()==b'Unable to wipe Data.\nDone processing script file','不是已识别的旧映射路径错误')
    lines=[v.strip() for v in raw.decode(errors='replace').splitlines() if v.strip()]
    marker="I:Command 'format data' received"
    require(lines.count(marker)==1,'不是唯一一次格式化请求')
    segment=lines[lines.index(marker):]
    tail=['I:checking for merges','I:Block device not present, cannot format Data.',
          'Unable to wipe Data.','Done processing script file','I:Done reading ORS command from command line',
          'I:operation_end - status=0',"I:Set page: 'main2'"]
    require(segment[-len(tail):]==tail and not any(re.search(r'(?i)make_f2fs|mkfs|mke2fs|sload|formatting|ERROR:',v) for v in segment),
            '失败日志包含其他操作或格式化器已执行，不能接续')
    allowed={marker,"I:Set page: 'singleaction_page'","I:operation_start: 'TWRP CLI Command'",
             "I:Inserting 'format data'","I:command is: 'format'","I:value is: 'data'"}
    require(all(v in allowed or re.fullmatch(r'I:Checking partition: /[a-z0-9_]+',v)
                or re.fullmatch(r'I:removing dynamic partition: [a-z0-9_]+',v) for v in segment[:-len(tail)]),
            '拒绝前包含其他操作，不按旧映射故障恢复')
    require(('Primary_Block_Device: /dev/block/'+name) in lines and any(v.startswith('Decrypted_Block_Device: /dev/block/dm-') for v in lines),
            '缺少此 userdata 的旧解密路径证据')
    return sha('\n'.join(segment).encode())

def untouched(root,j):
    s=j.data['steps']
    require(not ({STEP,'payload-write','esp-write','temporary-boot'} & s.keys())
            and not any((root/x).exists() for x in ('raw-format-progress.json','format-after-busy.log','format-after-busy-result.json','output/installation.json','output/preparation.json','output/deployment.json','output/boot.json')),
            '已有后续写入或接续记录；不能重复')

def review(root,j,d):
    untouched(root,j)
    bound=binding(root,j)
    repair=repair_boot_note(root,j)
    d.expected_boot=repair['boot_id'] if repair else bound['boot_id'];d.wait_recovery();deploy.assert_recovery(d,root)
    require(d.pin[-1]==d.expected_boot,'不是已核对的 TWRP 启动')
    gpt=deploy.saved_gpt(root,'after');deploy.same_gpt(d,gpt)
    require(recovery_usb.expected_name(gpt)==bound['userdata'] and deploy.boot_fingerprints(d)==load(root/'device/boot-fingerprints.json'),'引导分区或 userdata 与原机不一致')
    recovery_checks.format_ready(d,root,gpt)
    if bound.get('refusal_kind')=='r17-ota-precheck':
        import raw_data_format
        require(not repair and not (root/'format-data.log').exists(),'r17 检查失败仅支持原 Recovery 且未开始格式化的会话')
        rec=precheck_evidence(root,j.data['steps']['format']);spec=raw_data_format.preflight(d,root,gpt)
        recovery_usb.recheck(d,root,gpt,stage='format')
        require(sha(d.read(spec['userdata']['path'],0,8192))==rec['userdata_header_sha256']
                and sha(d.read(spec['metadata']['path'],0,16<<20))==rec['metadata_sha256'],
                '原检查失败后 userdata 或 metadata 已变化，停止接续')
        raw_data_format.snapshot_idle(d,gpt,spec)
        return bound,digest(root/'format-precheck-refusal.json')
    if repair:
        rec=saved_refusal(root,j)
        return bound,rec['proof']
    raw=query(d,'set -e; n=$(stat -c %s /tmp/recovery.log); test "$n" -le 2097152; cat /tmp/recovery.log')
    local=(root/'format-data.log').read_bytes()
    if b'Block device not present, cannot format Data.' in raw:
        import raw_data_format
        require(raw_data_format.selected(root),'旧映射路径故障需要受检的 Recovery 工具')
        proof=confirm_missing_output(raw,local,bound['userdata'])
        require(raw_data_format.selected(root),'不支持的 Recovery')
    else:proof=confirm_busy_output(raw,local,bound['userdata'])
    return bound,proof

def run(root,j,d,prompt=input):
    bound,proof=review(root,j,d)
    print('已核实原格式化拒绝记录与本机匹配，沿用已读回的 GPT，在当前已核对的 Recovery 中接续。')
    answer=prompt(f"设备 {d.serial}，iPadOS {bound['total_gib']} GiB，{bound['userdata']}。{SCOPE}。输入 yes 授权一次格式化，直接回车退出：")
    require(answer.strip().lower()=='yes','未授权接续格式化，没有写入')
    require(review(root,j,d)==(bound,proof),'确认后原设备或失败证据发生变化')
    gpt=deploy.saved_gpt(root,'after')
    # Unmount/idle mapper removal have their own guarded progress file. No format sent if they fail.
    deploy.prepare_rebuild_esp(d,root,'after','format-after-busy')
    deploy.prepare_android_format(d,root,gpt)
    target='/dev/block/'+bound['userdata']
    before=sha(d.read(target,0,8192))
    def one():
        result=deploy.format_android_esp(d,root,previous_f2fs_header=before)
        result.update(binding=bound,proof_sha256=proof,before_header_sha256=before,
                      new_log_sha256=digest(root/'format-after-busy.log'))
        save(root/'format-after-busy-result.json',result);return result
    j.step(STEP,one,destructive=True)
    require(recovered_format(root,j),'缺少格式化读回')

def cli():
    import argparse
    ap=argparse.ArgumentParser();ap.add_argument('--session',type=Path);ap.add_argument('--check-only',action='store_true')
    args=ap.parse_args()
    root=args.session or Path(input('输入失败时原 nabu-work 目录的完整路径：').strip().strip('"'))
    root=root.resolve();require((root/'deployment-state.json').is_file(),'需要原工作目录；不会新建部署会话')
    from package_contract import check_saved
    check_saved(root)
    lock=root/'installer.lock'
    with lock.open('x') as owner:owner.write(str(os.getpid()))
    try:
        j=Journal(root);d=Transport(root,j.data['serial'])
        android=d.mode()=='android'
        if not args.check_only and android:enter_for_repair(root,j,d)
        if args.check_only:
            if android:
                rec=review_android(root,j,d)
                print(json.dumps(dict(binding=rec['binding'],proof_sha256=rec['proof'],environment='android',ready_for_explicit_recovery_confirmation=True,device_writes=0),ensure_ascii=False));return
            bound,proof=review(root,j,d);print(json.dumps(dict(binding=bound,proof_sha256=proof,device_writes=0),ensure_ascii=False));return
        run(root,j,d)
    finally:lock.unlink()
    print('已读回新 Android 文件系统和 ESP，开始接续原部署。',flush=True)
    import main
    sys.argv=['main.py','start','--session',str(root),'--profile',j.data['profile_name']]
    main.main()
if __name__=='__main__':
    try:cli()
    except (OSError,RuntimeError,ValueError,KeyError,EOFError,KeyboardInterrupt) as e:
        print('已停止：'+str(e),file=sys.stderr);sys.exit(1)
