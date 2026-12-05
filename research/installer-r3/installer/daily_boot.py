"""GPU365 daily boot menu and menu-only service for an already installed target."""
import base64,gzip,json,os,re,sys,tomllib,uuid
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from core import Transport,require,load,save,sha,digest,read_number
from usb_link import query

MENU='EFI/UniXNU/unixnu.toml'
DAILY='nabu365-daily'
LOG=('nabu-log-slot=1','nabu-log-span=8')

def daily_menu(raw):
    """Render one default boot, the same boot with logging, and the reset action."""
    require(len(raw)<16000,'菜单过大')
    s=raw.decode('utf8');menu=tomllib.loads(s);order=[e['id'] for e in menu['entry']]
    base=['nabu365-setup','nabu8796','reset'];wanted=[DAILY,'nabu365-setup','reset']
    require(order in (base,[DAILY]+base,wanted),'不是受支持的 GPU365 部署菜单')
    rows={e['id']:e for e in menu['entry']};setup=rows['nabu365-setup'];args=setup['args'].split()
    require(setup['type']=='xnu' and setup['path']==r'\EFI\Nabu16\Payloads\kernel.macho' and
            setup['initrd']==r'\EFI\Nabu16\Payloads\bootstrap-install.apfs' and
            all(args.count(x)==1 for x in (*LOG,'nabu-test-package=GPU365')) and
            sum(w.split('=')[0] in ('nabu-log-slot','nabu-log-span') for w in args)==2,'GPU365 原初始化入口或日志参数不符')
    reset=rows['reset'];require(reset.get('type')=='action' and reset.get('action')=='reset','Android 返回项不正确')
    if 'nabu8796' in rows:
        ref=rows['nabu8796']
        require(ref['type']=='xnu' and ref['path']==setup['path'] and ref['args'].split()==args and
                ref['initrd']==r'\EFI\Nabu16\Payloads\bootstrap.apfs','原参考启动项无法确认')
    logged=dict(setup,title='iPadOS - With Log')
    daily=dict(setup,id=DAILY,title='iPadOS - No Log',args=' '.join(w for w in args if w not in LOG))
    if DAILY in rows:
        expected=daily if order==wanted else dict(daily,title='GPU365 - iPadOS (daily boot)')
        require(rows[DAILY]==expected and menu['boot']['default']==DAILY,'已有日常入口与本机初始化/参数不符')
    else:require(menu['boot']['default'] in ('nabu365-setup','nabu8796'),'原默认启动项无法确认')
    final=[daily,logged,dict(reset,title='Return to Android')]
    if menu['entry']==final:return raw
    sep='\r\n' if '\r\n' in s else '\n'
    prefix=s[:re.search(r'(?m)^\[\[entry\]\]\s*$',s).start()]
    prefix,n=re.subn(r'(?m)^default = "'+re.escape(menu['boot']['default'])+r'"(?=\r?$)','default = "'+DAILY+'"',prefix)
    require(n==1,'默认启动项不唯一')
    def section(row):return '[[entry]]'+sep+sep.join(k+' = '+json.dumps(v) for k,v in row.items())+sep*2
    out=(prefix+''.join(map(section,final))).encode()
    check=tomllib.loads(out.decode());menu['entry']=final;menu['boot']['default']=DAILY
    require(check==menu,'三项菜单读回不符')
    return out

def prepare_esp_menu(root,manifest):
    """r4 resumes can have already completed assemble. Preserve their original as-built evidence."""
    rows=[dict(x) for x in manifest['files']];overrides={}
    if manifest.get('trial')!='GPU365':return rows,overrides
    row,=[x for x in rows if x['path']==MENU]
    p=root/'output/chain'/MENU;raw=p.read_bytes();require(sha(raw)==row['sha256'] and len(raw)==row['bytes'],'本地启动菜单与组装收据不同')
    patched=daily_menu(raw)
    if patched!=raw:
        out=root/'output/menu-r13/unixnu.toml';out.parent.mkdir(exist_ok=True)
        out.write_bytes(patched);require(digest(out)==sha(patched),'日常启动菜单主机读回失败')
        row.update(bytes=len(patched),sha256=sha(patched));overrides[MENU]=out
    return rows,overrides

def mount_script(d,*,install=False):
    """Mount only the validated ESP for this invocation, even for Android su mount namespaces."""
    tmp='/tmp' if d.recovery else '/dev'
    mount=tmp+'/nabu-menu-'+uuid.uuid4().hex
    # Refuse an already-mounted partition, including another process's namespace at PID 1.
    s=('set -eu; test "$(readlink -f /dev/block/by-name/nabu_esp)" = /dev/block/sda35; '
       'dev=$(cat /sys/class/block/sda35/dev); test -n "$dev"; '
       'for mi in /proc/self/mountinfo /proc/1/mountinfo; do '
       'if grep -qE "^[0-9]+ [0-9]+ $dev " "$mi"; then echo "ESP already mounted"; exit 71; else test "$?" = 1; fi; done; '
       'case "$(stat -f -c %T '+tmp+')" in tmpfs|ramfs|rootfs) ;; *) exit 78;; esac; '
       'm='+mount+'; mkdir "$m"; mounted=0; cleanup() { if test "$mounted" = 1; then umount "$m" || return 1; fi; rmdir "$m"; }; '
       "trap 'rc=$?; trap - EXIT; cleanup || exit 77; exit \"$rc\"' EXIT; "
       'mount -t vfat -o '+('rw' if install else 'ro')+',nosuid,nodev,noexec /dev/block/sda35 "$m"; mounted=1; '
       'grep -qE "^[0-9]+ [0-9]+ $dev [^ ]+ $m .* - vfat " /proc/self/mountinfo; '
       'f="$m/'+MENU+'"; test -f "$f"; sum=$(sha256sum "$f"); h=${sum%% *}; ')
    return s

def fs_script(d,old,new,*,install=False):
    s=mount_script(d,install=install)
    if not install:return s+'echo "$h"'
    oldh,newh=sha(old),sha(new)
    payload=base64.b64encode(gzip.compress(new,mtime=0)).decode()
    return ('command -v gzip >/dev/null && command -v base64 >/dev/null || { echo "missing gzip/base64"; exit 127; }; '+
            s+'if test "$h" = '+newh+'; then echo "$h"; exit 0; fi; '
              'test "$h" = '+oldh+' || { echo "ESP menu changed"; exit 73; }; '
              't="$f.r5-'+uuid.uuid4().hex[:12]+'"; test ! -e "$t"; '
              'printf %s '+payload+' | base64 -d | gzip -dc >"$t"; '
              'sum=$(sha256sum "$t"); test "${sum%% *}" = '+newh+'; sync; mv -f "$t" "$f"; sync; '
              'sum=$(sha256sum "$f"); test "${sum%% *}" = '+newh+'; echo "${sum%% *}"')

def repair(root,prompt=input):
    from deploy import same_gpt,saved_gpt
    import recovery_checks
    root=Path(root).resolve();state=load(root/'deployment-state.json');steps=state['steps']
    require(state['profile_name']=='GPU365' and steps.get('esp-write',{}).get('status')=='done','需提供这台平板已写完 ESP 的 GPU365 原工作目录')
    before=load(root/'output/deployment.json');require(before['status']=='deployed-and-readback-verified','缺少原部署读回')
    row,=[r for r in before['files'] if r['path']==MENU]
    candidates=[root/'output/chain'/MENU,root/'output/daily-menu/unixnu.toml',root/'output/menu-r13/unixnu.toml']
    origin=next((p for p in candidates if p.is_file() and digest(p)==row['sha256']),None)
    require(origin is not None,'原部署菜单文件与收据不符')
    old=origin.read_bytes();new=daily_menu(old)
    require(len(old)==row['bytes'],'原部署菜单长度不符')
    d=Transport(root,state['serial'])
    d.wait_recovery() if d.mode()=='recovery' else d.wait_android()
    g=saved_gpt(root,'after');same_gpt(d,g)
    entries=[r for r in g.entries if r['name']=='nabu_esp' and r['index']==35];require(len(entries)==1,'目标 ESP 不匹配')
    size=read_number(d,'blockdev --getsize64 /dev/block/sda35')
    require(size==(entries[0]['end']-entries[0]['start']+1)*4096,'ESP 容量不匹配')
    recovery_checks.fat32_readback(d.read('/dev/block/sda35',0,4096),size)
    def readback():return query(d,fs_script(d,old,new)).decode().strip()
    actual=readback()
    sidecar=root/'output/daily-gpu-r14/readback.json'
    if sidecar.is_file():
        from daily_gpu_update import target_menu,NEW
        rec=load(sidecar)
        if (rec.get('status')=='daily-kernel-and-menu-verified' and rec.get('kernel')==NEW
                and rec.get('menu_sha256')==actual==sha(target_menu(old))):
            print('已确认设备使用 r14 无日志修复菜单，不会改回旧内核。');return
    if actual not in (sha(old),sha(new)):
        prev=root/'output/daily-menu-repair';rec=prev/'readback.json';file=prev/'daily-unixnu.toml'
        if rec.is_file() and file.is_file():
            prior=load(rec)
            if (prior.get('status')=='daily-menu-verified' and prior.get('old_sha256')==sha(old)
                    and prior.get('menu_sha256')==actual==digest(file) and daily_menu(file.read_bytes())==new):
                old=file.read_bytes()
    require(actual in (sha(old),sha(new)),'设备上的菜单与这台平板的原部署收据不同，未写入')
    out=root/'output/menu-repair-r13';out.mkdir(exist_ok=True)
    if actual==sha(new):
        save(out/'already-present.json',dict(status='daily-menu-present',menu_sha256=actual,new_writes=False))
        print('已确认设备包含三项启动菜单，本次没有写入。');return
    for p,b in ((out/'original-unixnu.toml',old),(out/'daily-unixnu.toml',new)):
        if not p.exists():p.write_bytes(b)
        require(p.read_bytes()==b,'本次菜单备份或预览不同')
    print('已核对原机、GPT、ESP 和原菜单。仅更新 EFI/UniXNU/unixnu.toml，保留原日志、系统与 Data。')
    if prompt('1 更新为三项启动菜单；0 退出 [0]：').strip()!='1':return
    require(d.shell(fs_script(d,old,new,install=True),timeout=90).decode().strip()==sha(new),'菜单替换未得到预期摘要')
    require(readback()==sha(new),'只读重新挂载后的菜单与预期不符')
    save(out/'readback.json',dict(status='daily-menu-verified',old_sha256=sha(old),menu_sha256=sha(new),default_entry=DAILY,
        partition_table_changed=False,log_extent_changed=False,data_changed=False,boots=0))
    print('三项菜单已更新并读回。默认第 1 项不写测试日志；仅第 2 项使用测试日志，第 3 项返回 Android。')

if __name__=='__main__':
    try:
        folder=input('故障机原 nabu-work-… 工作目录：').strip().strip('"')
        require(folder,'请指定原部署工作目录');root=Path(folder).resolve()
        require((root/'deployment-state.json').is_file(),'找不到原部署工作目录')
        lock=root/'installer.lock'
        with lock.open('x') as f:f.write(str(os.getpid()))
        try:repair(root)
        finally:lock.unlink()
    except (RuntimeError,ValueError,KeyError,OSError,KeyboardInterrupt) as e:print('未继续：'+str(e));sys.exit(1)
