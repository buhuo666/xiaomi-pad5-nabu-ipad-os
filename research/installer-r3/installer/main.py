"""Nabu portable deployment wizard. Importing this module never accesses a device."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import uuid
sys.path.insert(0,str(Path(__file__).resolve().parent))
from usb_link import query
from core import Transport,Journal,load,save,require,digest,sha,GIB,kernel_data_uuid_policy,confirm_erase,confirm_rebuild,split_userdata,rebuild_layout,pid_running,read_number,backup_policy,installation_started
import deploy
import identity
import assemble
import resources
import recovery_checks
from ipsw_input import check as check_ipsw, LABEL as IPSW_LABEL

def record_check(path,row):
    def checking(stage):
        row['check']=stage;save(path,row)
    return checking

KIT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(KIT/'tools'))
from resource_progress import Display, snapshot

def default_session():
    # Keep the default next to the extracted bundle, regardless of the PC's drive letters.
    import datetime
    return KIT.parent/('nabu-work-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))

def provision(root,profile_name):
    root=Path(root).resolve()
    from package_contract import enabled,check_session
    require(profile_name in enabled(),'此工具只部署 hackios010；旧版本会话请使用原版本工具接续。')
    if (root/'deployment-state.json').exists():
        check_session(root,profile_name)
        j=Journal(root);require(j.data['profile_name']==profile_name,'不能更改已有会话的测试包');return j
    require(not root.exists(),'新会话目录已存在；请使用新名称或已有有效会话')
    root.mkdir(parents=True)
    for name in ('tools','configs','host','firmware','system','reference','data-seed'):
        shutil.copytree(KIT/name,root/name,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    profile=load(KIT/'configs/deployment-profiles.json')[profile_name]
    for key in ('kernel','bootstrap','menu','boot') + (('install_bootstrap',) if 'install_bootstrap' in profile else ()):
        source=KIT/profile[key];target=root/profile[key];target.parent.mkdir(parents=True,exist_ok=True)
        if not target.exists():shutil.copy2(source,target)
    for rel in profile.get('auxiliary',[]):
        target=root/rel;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(KIT/rel,target)
    source=(KIT/profile['kernel']).with_name('prelink-report.json')
    shutil.copy2(source,(root/profile['kernel']).with_name('prelink-report.json'))
    shutil.copytree(KIT/profile['efi'],root/profile['efi'])
    check_session(root,profile_name)
    j=Journal(root);j.data.update(profile_name=profile_name,profile=profile);j.flush();return j

def launch_resources(root,args):
    path=Path(root)/'resources.json'
    if path.exists() and load(path).get('status')=='ready':
        require(resources.ready_resources(root),'资源状态为 ready 但缺少匹配系统收据')
        return None
    lock=Path(root)/'resource-worker.lock'
    if lock.exists():
        require(pid_running(int(lock.read_text())),'资源进程已中断；检查 resources-console.log 后再处理未完成文件。')
        return None
    cmd=[sys.executable,'-X','utf8',str(KIT/'installer/main.py'),'resources','--session',str(root),'--profile',args.profile]
    if args.proxy:cmd+=['--proxy',args.proxy]
    if args.ipsw:cmd+=['--ipsw',str(args.ipsw.resolve())]
    output=open(Path(root)/'resources-console.log','ab',buffering=0)
    flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
    proc=subprocess.Popen(cmd,stdout=output,stderr=subprocess.STDOUT,cwd=root,creationflags=flags);output.close()
    return proc

def scan(device,root):
    root=Path(root);device.wait_android();folder=root/'device/target';folder.mkdir(parents=True,exist_ok=True)
    props={name:query(device,'getprop '+name).decode().strip() for name in
        ('ro.product.device','ro.product.model','ro.build.version.release','ro.boot.slot_suffix','ro.boot.flash.locked')}
    require(props['ro.boot.slot_suffix'] in ('_a','_b'),'未知 A/B 槽')
    soc={key:read_number(device,'cat /sys/devices/soc0/'+key) for key in ('soc_id','serial_number')}
    require(soc['soc_id']==339,'目标 SoC 不属于已验证的 nabu SM8150 配置')
    mem=query(device,"grep '^MemTotal:' /proc/meminfo")
    from board_ram import memory
    classify_meminfo=memory.classify_meminfo
    ram,usable=classify_meminfo(mem.decode())
    serial=query(device,'getprop ro.serialno').decode().strip() or query(device,'getprop ro.boot.serialno').decode().strip()
    require(serial,'缺少硬件序号')
    result=dict(device_serial_sha256=sha(device.serial.encode()),hardware_serial=serial,adb_serial=device.serial,
        properties=props,soc_identity=soc,ram_gib=ram,android_memtotal_bytes=usable,root=True,device_writes_performed=False)
    save(folder/'inventory.json',result);save(root/'device/boot-fingerprints.json',deploy.boot_fingerprints(device))
    print('正在读取 sda GPT…',flush=True)
    gpt=deploy.get_gpt(device);deploy.save_gpt(root,gpt,'before')
    others=[]  # Other LUN partition tables are never rewritten by this installer.
    save(root/'device/target-info.json',dict(schema=1,identity=result,
        storage_lun='/dev/block/sda',storage_bytes=gpt.total*gpt.sector,logical_block_bytes=gpt.sector,
        userdata_number=next(e['index'] for e in gpt.entries if e['name']=='userdata'),
        partitions=gpt.entries,other_luns=others,all_fields_from_target=True,private=True))
    return result

def existing_installation(root):
    """Report an existing layout without admitting it to a destructive fresh install."""
    root=Path(root);gpt=deploy.saved_gpt(root,'before')
    parts=[p for p in gpt.entries if p['name'] in ('nabu_esp','nabu_system')]
    if not parts:return None
    result=dict(status='existing-ipados-partitions-detected',partitions=parts,
        fresh_install_allowed=False,available_modes=['reinstall','resize'],device_writes_performed=False,
        reason='已存在 iPadOS 分区；需明确选择保留 Android 重装或重分区重建。')
    save(root/'existing-installation.json',result)
    return result

def plan_layout(root,profile,total_gib,mode='fresh'):
    sys.path.insert(0,str(Path(root)/'tools'))
    from nabu_storage_layout import select_layout,geometry,require_kernel_capacity
    root=Path(root);template=load(root/'configs/nabu-storage-layout.json')
    require(profile['storage'] in ('legacy64','dynamic'),'未声明内核存储能力')
    if profile['storage']=='legacy64':
        require(total_gib==64,'GPU359 当前实测内核仅支持固定 64GiB；不能用任意大小的新布局。')
        cfg=template
    else:cfg=select_layout(template,total_gib)
    require_kernel_capacity(root/profile['kernel'],geometry(cfg))
    old=deploy.saved_gpt(root,'before')
    if mode=='fresh':
        new,plan=split_userdata(old,total_gib)
        plan.update(mode='fresh',changes_gpt=True,format_android=True,previous_logs_must_be_backed_up=False)
    else:
        require(mode in ('reinstall','resize'),'Unknown install mode')
        new,plan=rebuild_layout(old,total_gib,resize=mode=='resize')
    # New generic cores accept installation UUIDs; older kernels keep their fixed contract.
    if b'NABU STORAGE ABI: APFS_UUID_ANY' in (root/profile['kernel']).read_bytes():
        cfg['data']['container_uuid']=str(uuid.uuid4());cfg['data']['volume_uuid']=str(uuid.uuid4())
    kernel_data_uuid_policy(root/profile['kernel'],cfg,load(root/'configs/nabu-storage-layout.json'))
    save(root/'configs/selected-layout.json',cfg);deploy.save_gpt(root,new,'after')
    plan.update(storage=profile['storage'],data_gib=geometry(cfg).data_bytes//GIB,log_gib=1,ram_gib=load(root/'device/target/inventory.json')['ram_gib'])
    save(root/'partition-plan.json',plan);return plan

def permissions_roundtrip(device,root):
    root=Path(root);inv=load(root/'device/target/inventory.json');slot=inv['properties']['ro.boot.slot_suffix']
    save(root/'permission-progress.json',dict(stage='android-to-fastboot-about-to-start'))
    device.adb_call('reboot','bootloader',timeout=30);device.wait_fastboot(slot)
    save(root/'permission-progress.json',dict(stage='fastboot-verified-returning-android',unlocked=True))
    device.fb('reboot');device.wait_android()
    require(query(device,'getprop ro.boot.slot_suffix').decode().strip()==slot,'往返后槽位变化')
    serial=query(device,'getprop ro.serialno').decode().strip() or query(device,'getprop ro.boot.serialno').decode().strip()
    require(serial==inv['hardware_serial'],'往返后硬件序号不同')
    deploy.same_gpt(device,deploy.saved_gpt(root,'before'))
    require(deploy.boot_fingerprints(device)==load(root/'device/boot-fingerprints.json'),'往返后引导分区变化')
    result=dict(android_root=True,fastboot_unlocked=True,same_device_slot_gpt_boot=True)
    target=load(root/'device/target-info.json');target['permission_check']=result;save(root/'device/target-info.json',target)
    return result

def recovery_boot(device,root,image):
    root=Path(root);inv=load(root/'device/target/inventory.json')
    device.adb_call('reboot','bootloader',timeout=30);device.wait_fastboot(inv['properties']['ro.boot.slot_suffix'])
    selection=load(root/'recovery-selection.json')
    path=root/'recovery-usb'/getattr(device,'entry_phase','recovery-enter')
    row=dict(image_sha256=selection['sha256'],phase='about-to-send-boot',previous_boot=device.previous_boot)
    save(path,row)
    output=device.fb('boot',image,timeout=120)
    row['phase']='fastboot-accepted' if output is not None else 'fastboot-reply-unknown'
    save(path,row)
    (root/'recovery-boot.log').write_text(output or 'No fastboot reply; verifying the destination without resending boot.',encoding='utf-8')
    boot_id=device.wait_recovery()
    row.update(phase='checking-environment',boot_id=boot_id);save(path,row)
    result=verify_recovery_environment(device,root,image,on_check=record_check(path,row))
    row.update(phase='verified');save(path,row);return result

def verify_recovery_environment(device,root,image,*,on_check=None):
    def stage(key,message):
        if on_check:on_check(key)
        print(message,flush=True)
    stage('target','已识别本机 TWRP 并绑定本次启动。正在核对 Recovery 环境：机型、槽位与 SoC。')
    deploy.assert_recovery(device,root)
    stage('tools','已识别 Recovery，正在检查所需工具及内存中的映射工具。')
    recovery_checks.capability(device,load(Path(root)/'partition-plan.json')['changes_gpt'])
    stage('persist','正在只读核对本机 persist 的 Wi-Fi 和蓝牙地址。')
    identity.verify(device,root)
    result=dict(recovery_verified=True,image=str(image),boot_id=device.pin[-1],twrp=query(device,'getprop ro.twrp.version').decode().strip())
    stage('complete','Recovery 环境核对通过。')
    return result

def resume_secondary(journal,device,root,image,phase,note):
    """Finish only the readbacks following a documented secondary temporary boot."""
    steps=journal.data['steps'];old=steps[phase]
    require(old['status'] in ('running','failed') and phase in ('recovery-reenter','recovery-refresh'),'无待核对的临时启动')
    require(note.get('phase') in ('fastboot-accepted','fastboot-reply-unknown','checking-environment','verified')
            and note.get('previous_boot'),'缺少该次临时启动的独立记录，不能判为已完成')
    forbidden={'format','payload-write','esp-write','temporary-boot'}
    if phase=='recovery-reenter':forbidden.update(('old-install-backup','old-log-clear','write-gpt','recovery-refresh'))
    require(not forbidden.intersection(steps),'后面已有写入步骤，不能重置记录')
    after=phase=='recovery-refresh'
    if after:
        require(steps.get('write-gpt',{}).get('status')=='done' and load(root/'gpt/write-progress.json')['stage']=='both-copies-readback-verified','GPT 写入未得到两份读回，不接续')
    device.expected_boot=note.get('boot_id');device.previous_boot=note['previous_boot']
    boot=device.wait_recovery();path=root/'recovery-usb'/phase
    note.update(phase='checking-environment',boot_id=boot);save(path,note)
    result=verify_recovery_environment(device,root,image,on_check=record_check(path,note))
    deploy.same_gpt(device,deploy.saved_gpt(root,'after' if after else 'before'))
    require(deploy.boot_fingerprints(device)==load(root/'device/boot-fingerprints.json'),'接续时 Android 引导分区变化')
    result.update(additional_boots=0,resumed_in_existing_recovery=True)
    note.update(phase='verified');save(path,note)
    steps[phase]=dict(status='done',started=old['started'],finished=time.time(),destructive=True,result=result,previous_attempt=old)
    journal.flush()

def resume_recovery_verification(journal,device,root,image):
    """Finish a failed entry check in the already-running Recovery; never boot again."""
    steps=journal.data['steps'];previous=steps.get('recovery-enter')
    require(previous and previous['status'] in ('failed','running'),'没有待核对的 Recovery 进入记录')
    writes=('old-install-backup','old-log-clear','write-gpt','recovery-refresh','format','payload-write','esp-write','temporary-boot')
    require(not any(name in steps for name in writes),'已有设备写入阶段记录，不能通过 Recovery 核对重置接续状态')
    print('接续已进入的 Recovery：只补做设备、persist 和分区核对，不再次临时启动。',flush=True)
    path=Path(root)/'recovery-usb/recovery-enter';note=load(path) if path.is_file() else None
    if note:
        require(note['image_sha256']==load(Path(root)/'recovery-selection.json')['sha256'],'原阶段记录的 Recovery 镜像不同')
        device.expected_boot=note.get('boot_id');device.previous_boot=note.get('previous_boot')
    boot=device.wait_recovery()
    if note:note.update(phase='checking-environment',boot_id=boot);save(path,note)
    result=verify_recovery_environment(device,root,image,on_check=record_check(path,note) if note else None)
    inv=load(Path(root)/'device/target/inventory.json')
    require(query(device,'getprop ro.boot.slot_suffix').decode().strip()==inv['properties']['ro.boot.slot_suffix'],'Recovery 槽位与原会话不同')
    deploy.same_gpt(device,deploy.saved_gpt(root,'before'))
    require(deploy.boot_fingerprints(device)==load(Path(root)/'device/boot-fingerprints.json'),'Recovery 接续时引导分区变化')
    result.update(resumed_in_existing_recovery=True,additional_boots=0)
    if note:note.update(phase='verified');save(path,note)
    save(Path(root)/'recovery-resume.json',dict(previous_attempt=previous,result=result,verified=time.time(),device_writes=False))
    steps['recovery-enter']=dict(status='done',started=previous['started'],finished=time.time(),
        destructive=True,result=result,previous_attempt=previous)
    journal.flush()
    return result

def reenter_if_android(journal,device,root,image):
    """Handle a user return to Android after completed Recovery verification, before writes."""
    if device.mode()=='recovery':return
    steps=journal.data['steps']
    writes=('old-install-backup','old-log-clear','write-gpt','recovery-refresh','format','payload-write','esp-write','temporary-boot')
    require(not any(name in steps for name in writes),'设备已返回 Android 且已有写入记录；停止，不重新开始部署')
    require('recovery-reenter' not in steps,'本会话已执行过 Recovery 再进入；先核对记录，不重复启动')
    print('检测到已手动回 Android；核对原会话后重新临时进入 Recovery。',flush=True)
    device.wait_android()
    inv=load(Path(root)/'device/target/inventory.json')
    serial=query(device,'getprop ro.serialno').decode().strip() or query(device,'getprop ro.boot.serialno').decode().strip()
    require(serial==inv['hardware_serial'],'Android 硬件序号变化')
    require(query(device,'getprop ro.boot.slot_suffix').decode().strip()==inv['properties']['ro.boot.slot_suffix'],'Android 槽位变化')
    identity.verify(device,root);deploy.same_gpt(device,deploy.saved_gpt(root,'before'))
    require(deploy.boot_fingerprints(device)==load(Path(root)/'device/boot-fingerprints.json'),'Android 引导分区变化')
    journal.step('recovery-reenter',lambda:recovery_boot(device,root,image),destructive=True)

def wait_resources(root,proc):
    display=Display()
    while True:
        p=Path(root)/'resources.json';state=load(p) if p.exists() else {'status':'starting'}
        print(display.line(snapshot(root,state)),flush=True)
        if state['status']=='ready':
            if proc:proc.wait(timeout=20)
            return state
        require(state['status']!='failed','资源准备失败：'+state.get('error','')+'；详见 resources-console.log')
        require(not proc or proc.poll() is None,'资源工作进程异常结束；详见 resources-console.log')
        lock=Path(root)/'resource-worker.lock'
        if proc is None and lock.exists():require(pid_running(int(lock.read_text())),'后台资源进程已退出')
        time.sleep(2)

def final_boot(device,root,profile):
    root=Path(root);deploy.assert_recovery(device,root);deploy.verify_log_before_boot(device,root)
    require(load(root/'output/deployment.json')['status']=='deployed-and-readback-verified','部署未完成')
    inv=load(root/'device/target/inventory.json');image=root/'output'/('boot-'+profile['trial']+'.img')
    save(root/'output/boot.json',dict(status='boot-about-to-start',image=str(image),temporary_boot_attempts=1))
    device.adb_call('reboot','bootloader',timeout=30);device.wait_fastboot(inv['properties']['ro.boot.slot_suffix'])
    output=device.fb('boot',image)
    if output is None:
        from first_screen import wait_boot_identity
        wait_boot_identity(root)
    (root/'output/fastboot-boot.txt').write_text(output or 'No fastboot reply; original native USB target verified.',encoding='utf-8')
    result=dict(status='fastboot-boot-command-succeeded-execution-unverified',image=str(image),temporary_boot_attempts=1,
                desktop_user_confirmation_required=True,log=load(root/'output/preparation.json'))
    if output is None:result.update(status='native-usb-target-verified-after-lost-reply',fastboot_reply_received=False)
    save(root/'output/boot.json',result);return result

def display_plan(root,serial,plan):
    root=Path(root);inv=load(root/'device/target/inventory.json');old=deploy.saved_gpt(root,'before')
    print('\n清空前最后核对',flush=True)
    print(f"设备：{inv['properties']['ro.product.model']} / nabu；USB 序号：{serial}；RAM：{inv['ram_gib']}GiB；槽：{inv['properties']['ro.boot.slot_suffix']}")
    print(f'磁盘：/dev/block/sda，{old.total*old.sector/GIB:.2f}GiB，逻辑块 {old.sector} 字节')
    print('分区名         编号   原始 LBA                  新 LBA                    新容量 GiB')
    for e in plan['partitions']:
        if e['name'] not in ('userdata','nabu_esp','nabu_system'):continue
        previous=next((x for x in old.entries if x['index']==e['index']),None)
        before=f"{previous['start']}..{previous['end']}" if previous else '未分配'
        print(f"{e['name']:14} {e['index']:4}   {before:25} {e['start']}..{e['end']}   {(e['end']-e['start']+1)*4096/GIB:.2f}")
    if plan['mode']=='reinstall':print('清空范围：iPadOS 系统、应用、账号、Data、nabu_esp 和旧日志；保留 Android 数据及 GPT。')
    else:print('清空范围：Android userdata 的应用、账号、文件及加密状态，以及 iPadOS 全部资源。')
    if plan['mode']=='resize':
        print(f"归还 Android：{plan['android_bytes_returned']/GIB:.2f} GiB；从 Android 取用：{plan['android_bytes_taken']/GIB:.2f} GiB")
    if plan.get('previous_logs_must_be_backed_up',plan['mode']!='fresh'):
        print('旧安装处理：完整备份旧 ESP 和日志后继续。')
    elif plan['mode']=='reinstall':
        print('重建部署：不备份旧 ESP 和日志；确认后格式化 ESP 并写入 iPadOS；保留 Android 数据及 GPT。')
    else:
        print('全新部署：不备份旧 ESP 和日志；确认后直接分区、格式化和写入。')
    print('完整计划：'+str(root/'partition-plan.json'))

def start(args):
    if args.ipsw:check_ipsw(args.ipsw,load(KIT/'configs/firmware.json'))
    root=args.session.resolve();journal=provision(root,args.profile);profile=journal.data['profile']
    # One installer process per session; remove only this lock on normal exit.
    lock=root/'installer.lock'
    require(not lock.exists(),'该会话已有进程或上次异常退出。先检查状态，不能并发运行。')
    with lock.open('x') as owner:owner.write(str(os.getpid()))
    proc=None
    try:
        require(not journal.data['steps'].get('temporary-boot'),'此会话已经开始过临时启动；禁止重复启动。')
        progress=root/'gpt/write-progress.json'
        gptstep=journal.data['steps'].get('write-gpt')
        require(not ((gptstep and gptstep['status']!='done') or (progress.exists() and not gptstep)),
                '原会话已有未完成的 GPT 写入步骤或进度；本工具不会自动重做。请保留设备现状、deployment-state.json 和 gpt/write-progress.json（如存在）以便核对。')
        import format_busy
        recovered=format_busy.recovered_format(root,journal)
        import payload_resume
        payload_recovered=payload_resume.recovered_payload(root,journal)
        proc=launch_resources(root,args)
        # A failed later LUN read can occur after the Android identity was saved.
        # Keep that binding when retrying the read-only scan in the same session.
        partial_inventory=root/'device/target/inventory.json'
        bound_serial=journal.data.get('serial')
        if not bound_serial and partial_inventory.is_file():bound_serial=load(partial_inventory)['adb_serial']
        device=Transport(root,bound_serial)
        # Completed steps can skip scan/permission transitions when resuming.
        if bound_serial and 'recovery-enter' not in journal.data['steps'] and not (journal.data['steps'].get('permission-roundtrip') and journal.data['steps']['permission-roundtrip']['status']!='done'):
            device.wait_android()
        print('资源已就绪，沿用原会话。' if (root/'resources.json').exists() and load(root/'resources.json').get('status')=='ready' else '资源准备已在后台启动；请连接已授权 root/USB 调试的 nabu。',flush=True)
        inv=journal.step('scan',lambda:scan(device,root))
        device.serial=inv['adb_serial'];journal.data['serial']=device.serial;journal.flush()
        existing=existing_installation(root)
        mode=getattr(args,'mode','auto')
        stored=journal.data.get('install_mode')
        if stored:
            require(mode in ('auto',stored),'此会话已规划另一种模式；使用新的会话或原模式继续')
            mode=stored
        if existing:
            print('扫描完成：此设备已有 iPadOS 分区。',flush=True)
            for p in existing['partitions']:
                print(f"  {p['name']} (sda{p['index']}): {(p['end']-p['start']+1)*4096/GIB:.2f} GiB")
            if mode=='fresh' or (mode=='auto' and args.plan_only):
                print('已保存 existing-installation.json；没有分区、格式化或重启。')
                print('重建可选 --mode reinstall（保留 Android）或 --mode resize（清空两边并重新分配容量）。')
                print('资源状态见 resources.json / resources-console.log。');return
            if mode=='auto':
                choice=input('1 保留 Android 重装 iPadOS（不备份旧 ESP 和日志）；2 全新部署（清空两边，不备份旧安装）；0 退出 [0]: ').strip() or '0'
                if choice=='0':return
                require(choice in ('1','2'),'无效重建选项')
                mode='reinstall' if choice=='1' else 'resize'
        else:
            require(mode in ('auto','fresh'),'没有完整的旧 iPadOS 分区，不能使用重建模式')
            mode='fresh'
        journal.data['install_mode']=mode;journal.flush()
        plan_row=journal.data['steps'].get('plan')
        if plan_row and plan_row['status']=='done':total=plan_row['result']['total_gib']
        elif args.total_gib:total=args.total_gib
        elif mode=='reinstall':
            total=sum((p['end']-p['start']+1)*4096 for p in existing['partitions'])//GIB
        else:
            print(f"机型：{inv['properties']['ro.product.model']}；RAM：{inv['ram_gib']} GiB；包：{args.profile}")
            print('所选旧内核仅固定 64GiB。' if profile['storage']=='legacy64' else '动态布局最少 32GiB，ESP 4GiB/系统 10GiB/日志 1GiB。')
            total=int(input('分配给 iPadOS 的总空间 GiB [64]: ').strip() or '64')
        plan=journal.step('plan',lambda:plan_layout(root,profile,total,mode))
        backup_old=backup_policy(root,mode,plan,journal.data['steps'],device.serial)
        print(json.dumps({k:plan[k] for k in ('total_gib','old_userdata_bytes','new_userdata_bytes','data_gib','ram_gib')},ensure_ascii=False,indent=2))
        if args.plan_only:
            print('只生成分区计划；没有切换设备模式或写设备。后台资源准备继续。');return
        if journal.data['steps'].get('permission-roundtrip',{}).get('status')=='done':
            print('沿用已完成的 Android → fastboot → Android 权限核对，不再重启。',flush=True)
        else:print('正在核对权限：Android → fastboot → Android，回到 Android 后再检查无线服务。',flush=True)
        journal.step('permission-roundtrip',lambda:permissions_roundtrip(device,root),destructive=True)
        if journal.data['steps'].get('identity',{}).get('status')!='done':
            print('正在 Android 核对 Wi-Fi、蓝牙实际开关，再读取本机身份；尚未进入 Recovery。',flush=True)
        journal.step('identity',lambda:identity.prepare(device,root))
        journal.step('resources',lambda:wait_resources(root,proc))
        def data_bundle():
            subprocess.run([str(root/'host/python/python.exe'),'-X','utf8',str(root/'tools/prepare_selected_data.py')],cwd=root,check=True)
            return {'status':'host-data-prepared'}
        journal.step('data-bundle',data_bundle)
        journal.step('assemble',lambda:assemble.build(root,profile,inv['ram_gib'], new_data=True) if 'install_bootstrap' in profile else assemble.build(root,profile,inv['ram_gib']))
        print('资源与本机启动链已完成：'+str(root/'output'),flush=True)
        if args.prepare_only:
            print('已按 --prepare-only 停在写入前；无线保持关闭。');return
        from recovery_choice import select as select_recovery
        recovery=select_recovery(root,inv['properties']['ro.build.version.release'],args.recovery)
        recovery_row=journal.data['steps'].get('recovery-enter')
        steps=journal.data['steps']
        phases=('format-repair-enter','recovery-refresh','recovery-reenter','recovery-enter')
        phase=next((p for p in phases if p in steps),'recovery-enter')
        device.entry_phase=phase;phase_path=root/'recovery-usb'/phase
        note=load(phase_path) if phase_path.is_file() else {}
        if note:require(note['image_sha256']==load(root/'recovery-selection.json')['sha256'],'原阶段记录的 Recovery 镜像不同')
        needs_capability=False
        if recovery_row:
            mode_now=device.mode()
            if mode_now=='recovery':
                device.expected_boot=note.get('boot_id') or (steps[phase].get('result') or {}).get('boot_id')
                device.previous_boot=note.get('previous_boot')
                device.wait_recovery()
            if phase!='recovery-enter' and steps[phase]['status']!='done':
                resume_secondary(journal,device,root,recovery,phase,note)
            elif recovery_row['status']!='done':
                resume_recovery_verification(journal,device,root,recovery)
            elif mode_now=='android':
                device.entry_phase='recovery-reenter'
                reenter_if_android(journal,device,root,recovery)
            else:needs_capability=True  # Already done in an earlier run, not verified in this process.
        else:
            journal.step('recovery-enter',lambda:recovery_boot(device,root,recovery),destructive=True)
        device.wait_recovery();deploy.assert_recovery(device,root)
        if needs_capability:recovery_checks.capability(device,plan['changes_gpt'])
        if backup_old and journal.data['steps'].get('old-log-clear',{}).get('status')=='done' and 'write-gpt' not in journal.data['steps'] and 'format' not in journal.data['steps']:
            recovery_checks.verify_saved_backup(root,journal,plan)
        if not installation_started(journal.data['steps']):
            deploy.same_gpt(device,deploy.saved_gpt(root,'before'))
            display_plan(root,device.serial,plan)
            consent=confirm_erase(device.serial,total) if mode=='fresh' else confirm_rebuild(device.serial,total,mode)
            consent.update(mode=mode,old_installation_backup_required=backup_old)
            save(root/'erase-consent.json',consent)
        if backup_old:
            if 'old-install-backup' not in steps:deploy.prepare_rebuild_esp(device,root,'before','backup')
            journal.step('old-install-backup',lambda:deploy.backup_old_installation(device,root),destructive=True)
            if 'old-log-clear' not in steps:deploy.prepare_rebuild_esp(device,root,'before','clear-old-log')
            journal.step('old-log-clear',lambda:deploy.clear_old_logs(device,root),destructive=True)
        if plan['changes_gpt']:
            if 'write-gpt' not in journal.data['steps']:
                require(not (root/'gpt/write-progress.json').exists(),'存在 GPT 写入进度，不能重新准备分区')
                deploy.same_gpt(device,deploy.saved_gpt(root,'before'))
                if mode=='resize':deploy.prepare_rebuild_esp(device,root,'before','gpt')
                deploy.offline_userdata(device,root)
                commit_gpt=deploy.arm_gpt_write(device,root)
                journal.step('write-gpt',commit_gpt,destructive=True)
            device.entry_phase='recovery-refresh'
            journal.step('recovery-refresh',lambda:recovery_boot(device,root,recovery),destructive=True)
            device.wait_recovery()
        if 'format' not in journal.data['steps']:
            after_gpt=deploy.saved_gpt(root,'after')
            recovery_checks.format_ready(device,root,after_gpt)
            deploy.prepare_rebuild_esp(device,root,'after','format')
            if plan['format_android']:deploy.prepare_android_format(device,root,after_gpt)
        if not recovered:journal.step('format',lambda:deploy.format_android_esp(device,root),destructive=True)
        if 'payload-write' not in steps:deploy.prepare_rebuild_esp(device,root,'after','payload')
        if not payload_recovered:journal.step('payload-write',lambda:deploy.write_payloads(device,root),destructive=True)
        if 'esp-write' not in steps:deploy.prepare_rebuild_esp(device,root,'after','esp-write')
        journal.step('esp-write',lambda:deploy.write_esp(device,root),destructive=True)
        if args.no_boot:
            print('已部署读回，按 --no-boot 保持 Recovery。新日志已预留，勿新开会话覆盖。');return
        journal.step('temporary-boot',lambda:final_boot(device,root,profile),destructive=True)
        print('临时启动命令已发送。请观察桌面；IMG 已保存在 '+str(root/'output'/('boot-'+profile['trial']+'.img')))
    finally:
        lock.unlink(missing_ok=True)

def main():
    parser=argparse.ArgumentParser(description='nabu 通用部署入口；默认 hackios010；清空前请核对设备及范围，并手动输入 yes。')
    parser.add_argument('action',choices=('start','resources','status','collect'))
    parser.add_argument('--session',type=Path,help='独立工作目录；新安装默认在工具包旁自动建立，不要求固定盘符')
    parser.add_argument('--profile',choices=tuple(__import__('package_contract').enabled()),default='hackios010')
    parser.add_argument('--ipsw',type=Path,help='已有 '+IPSW_LABEL+' IPSW；否则后台下载')
    parser.add_argument('--proxy',help='可选下载代理 URL；默认直接连接，不读取其他电脑的代理配置')
    parser.add_argument('--total-gib',type=int)
    parser.add_argument('--mode',choices=('auto','fresh','reinstall','resize'),default='auto',
        help='auto 自动判断；reinstall 保留 Android 重装；resize 清空两边并调整容量/归还空间')
    parser.add_argument('--recovery',type=Path,help='可选已验证的 nabu Recovery；默认使用包内匹配版本')
    parser.add_argument('--plan-only',action='store_true',help='只读扫描及规划，不切换无线或模式')
    parser.add_argument('--prepare-only',action='store_true',help='完成权限往返和本机资源合成后停在分区前')
    parser.add_argument('--no-boot',action='store_true',help='部署后停在 Recovery，不执行 iPadOS 临时启动')
    args=parser.parse_args()
    if args.session is None:
        if args.action in ('status','collect'):parser.error('查询或回收必须指定原安装工作目录 --session')
        args.session=default_session()
    if args.action=='status':print(json.dumps(load(args.session/'deployment-state.json'),ensure_ascii=False,indent=2))
    elif args.action=='collect':
        journal=Journal(args.session)
        require((args.session/'output/preparation.json').is_file(),'本会话尚无已验证的日志预留')
        device=Transport(args.session,journal.data['serial'])
        result=journal.step('collect',lambda:deploy.collect(device,args.session),destructive=True)
        print(json.dumps(result,ensure_ascii=False,indent=2))
    elif args.action=='resources':
        if args.ipsw:check_ipsw(args.ipsw,load(KIT/'configs/firmware.json'))
        provision(args.session,args.profile);resources.prepare(args.session,args.ipsw,args.proxy)
    else:start(args)

if __name__=='__main__':
    try:main()
    except (RuntimeError,ValueError,KeyError,FileNotFoundError,subprocess.SubprocessError,KeyboardInterrupt) as e:
        print('\n已停止：'+str(e),file=sys.stderr);sys.exit(1)
