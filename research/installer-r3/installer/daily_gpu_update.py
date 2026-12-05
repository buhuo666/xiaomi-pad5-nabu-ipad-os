"""Update only entry 1 of a deployed GPU365 ESP; never read or reset a log slot."""
from pathlib import Path
import argparse,base64,json,os,re,sys,tomllib,uuid
sys.path.insert(0,str(Path(__file__).resolve().parent))
from core import Transport,load,save,require,sha,digest,read_number
from usb_link import query
import deploy,recovery_checks,daily_boot as menu

KIT=Path(__file__).resolve().parents[1]
PAY='EFI/Nabu16/Payloads/'
K=PAY+'kernel.macho';ALT=PAY+'kernel-daily-r14.macho'
OLD='f1ec988a9a899e489b859e547ddfc05e75fe853cf1e602b273d8eef8fa0c04e5'
NEW='004f83e19a2ea893b0f3bbb58b35f275ffe1b19ed022eec74985cf275ffb36ba'

def target_menu(raw):
    standard=menu.daily_menu(raw);cfg=tomllib.loads(standard.decode());first=cfg['entry'][0]
    original=first['path'];require(original==chr(92)+K.replace('/',chr(92)),'原菜单内核路径不正确')
    wanted=chr(92)+ALT.replace('/',chr(92));match=r'(?m)^path = '+re.escape(json.dumps(original))+r'(?=\r?$)'
    updated,n=re.subn(match,lambda _: 'path = '+json.dumps(wanted),standard.decode(),count=1)
    first['path']=wanted
    require(n==1 and tomllib.loads(updated)==cfg,'更新必须只改变第 1 项的内核路径')
    return updated.encode()

def make_plan(root):
    j=load(root/'deployment-state.json');deployed=load(root/'output/deployment.json')
    require(j['profile_name']=='GPU365' and j['steps']['esp-write']['status']=='done' and
            deployed['status']=='deployed-and-readback-verified','需要已完成 ESP 读回的本机 GPU365 原会话')
    rows={x['path']:x for x in deployed['files']};kernel=KIT/'artifacts/GPU365/kernel.macho';chain=root/'output/chain'
    require(digest(kernel)==NEW and rows[K]['sha256'] in (OLD,NEW),'旧内核或更新包版本不符')
    def check(rel):
        p=chain/rel;r=rows[rel]
        require(p.is_file() and p.stat().st_size==r['bytes'] and digest(p)==r['sha256'],'原本机组装文件与部署记录不符：'+rel)
        return r['sha256']
    original=check(K);adt=check(K+'.adt')
    rec=rows[menu.MENU]
    candidates=[chain/menu.MENU,root/'output/daily-menu/unixnu.toml',root/'output/menu-r13/unixnu.toml']
    raw=next((p.read_bytes() for p in candidates if p.is_file() and p.stat().st_size==rec['bytes'] and digest(p)==rec['sha256']),None)
    require(raw is not None,'找不到与原读回相符的 ESP 菜单')
    allowed={sha(raw):raw};result=target_menu(raw)
    for folder in ('daily-menu-repair','menu-repair-r13'):
        p=root/'output'/folder;receipt=p/'readback.json';f=p/'daily-unixnu.toml'
        if not receipt.is_file():continue
        r=load(receipt);require(r['status']=='daily-menu-verified' and r['old_sha256'] in allowed and f.is_file()
                                and digest(f)==r['menu_sha256'] and target_menu(f.read_bytes())==result,'旧菜单修复收据不匹配')
        allowed[r['menu_sha256']]=f.read_bytes()
    return dict(serial=j['serial'],kernel=kernel,original=original,adt=adt,menus=allowed,updated=result)

def body(plan,*,staged=None,token=None,observed_menu=None):
    """FAT directory commands, evaluated only inside a mount verified by mount_script."""
    adh=plan['adt'];original=plan['original'];mh=sha(plan['updated'])
    require(all(re.fullmatch('[0-9a-f]{64}',v) for v in (adh,original,mh,*plan['menus'])),'文件摘要异常')
    init=('sumfile() { sum=$(sha256sum "$1") || return 1; printf %s "\u0024{sum%% *}"; }; '
          'orig="$m/'+K+'"; alt="$m/'+ALT+'"; test "$(sumfile "$orig")" = '+original+'; '
          'test "$(sumfile "$orig.adt")" = '+adh+'; '
          'for item in "$alt" "$alt.adt"; do if test -e "$item"; then '
          'want='+NEW+'; if test "$item" = "$alt.adt"; then want='+adh+'; fi; test "$(sumfile "$item")" = "$want"; fi; done; ')
    success='test "$(sumfile "$alt")" = '+NEW+'; test "$(sumfile "$alt.adt")" = '+adh+'; '
    init+=('if test "$h" = '+mh+'; then '+success+'echo installed; exit 0; fi; '
           'case "$h" in '+'|'.join(plan['menus'])+') ;; *) echo "unexpected ESP menu"; exit 72;; esac; ')
    if staged is None:return init+'echo "$h"'
    require(observed_menu in plan['menus'],'缺少此次只读核对的菜单摘要')
    require(re.fullmatch(r'/tmp/nabu-daily-[0-9a-f]{32}/kernel',staged) and re.fullmatch('[0-9a-f]{32}',token),'内存暂存名不正确')
    payload=base64.b64encode(plan['updated']).decode('ascii')
    return (init+'test "$h" = '+observed_menu+'; test "$(sumfile '+staged+')" = '+NEW+'; '
            'copy_new() { if ! test -e "$2"; then t="$2.part-'+token+'"; test ! -e "$t"; '
            'cp "$1" "$t"; test "$(sumfile "$t")" = "$3"; sync; mv "$t" "$2"; fi; test "$(sumfile "$2")" = "$3"; }; '
            'copy_new '+staged+' "$alt" '+NEW+'; copy_new "$orig.adt" "$alt.adt" '+adh+'; '+success+
            't="$f.part-'+token+'"; test ! -e "$t"; printf %s '+payload+' | base64 -d >"$t"; '
            'test "$(sumfile "$t")" = '+mh+'; test "$(sumfile "$f")" = "$h"; sync; mv -f "$t" "$f"; sync; '
            'test "$(sumfile "$f")" = '+mh+'; echo installed')

def update(root,p,prompt=input):
    if p['original']==NEW:print('原部署已经使用修复内核，不需要更新。');return
    d=Transport(root,p['serial']);require(d.mode()=='recovery','请在原平板进入 TWRP 后再运行，不会代为重启。')
    d.wait_recovery();deploy.assert_recovery(d,root);g=deploy.saved_gpt(root,'after');deploy.same_gpt(d,g)
    esp,=[x for x in g.entries if x['name']=='nabu_esp' and x['index']==35]
    size=read_number(d,'blockdev --getsize64 /dev/block/sda35')
    require(size==(esp['end']-esp['start']+1)*4096,'ESP 容量不匹配')
    recovery_checks.fat32_readback(d.read('/dev/block/sda35',0,4096),size)
    def observe():return query(d,menu.mount_script(d)+body(p),timeout=120).decode().strip()
    actual=observe();out=root/'output/daily-gpu-r14'
    def finish():
        save(out/'readback.json',dict(status='daily-kernel-and-menu-verified',kernel=NEW,original_kernel=p['original'],
             original_adt=p['adt'],menu_sha256=sha(p['updated']),diagnostic_kernel_replaced=False,log_access=False,boots=0))
    if actual=='installed':finish();print('第 1 项的修复内核及设备树已读回，本次没有写入。');return
    require(actual in p['menus'] and not (out/'write-intent.json').exists(),'菜单不匹配或已有未完成写入；不会重发。')
    print('只为第 1 项添加修复内核和本机设备树；第 2 项仍用原内核，不触碰诊断记录。')
    if prompt('1 更新第 1 项；0 退出 [0]：').strip()!='1':return
    token=uuid.uuid4().hex;folder='/tmp/nabu-daily-'+token;stage=folder+'/kernel'
    out.mkdir(parents=True,exist_ok=True);(out/'original-menu.toml').write_bytes(p['menus'][actual]);(out/'updated-menu.toml').write_bytes(p['updated'])
    d.shell('set -e; case "$(stat -f -c %T /tmp)" in tmpfs|ramfs|rootfs) ;; *) exit 78;; esac; umask 077; mkdir '+folder)
    try:
        d.adb_call('push',str(p['kernel']),stage,timeout=180)
        require(query(d,'sha256sum '+stage).split()[0].decode()==NEW,'内存中内核摘要不符')
        save(out/'write-intent.json',dict(original_menu_sha256=actual,updated_menu_sha256=sha(p['updated']),kernel=NEW,boot_id=d.pin[-1]))
        require(d.shell(menu.mount_script(d,install=True)+body(p,staged=stage,token=token,observed_menu=actual),timeout=240).decode().strip()=='installed','ESP 写入缺少回执')
        require(observe()=='installed','重新只读挂载核对失败')
        finish()
    finally:
        # The transport verifies the same Recovery boot. Only our two private tmpfs names.
        try:d._guarded('rm -f '+stage+' && rmdir '+folder,6)
        except (RuntimeError,OSError):pass
    print('更新并读回成功。下次选第 1 项即可；没有启动平板。')

def cli():
    ap=argparse.ArgumentParser();ap.add_argument('--session',type=Path);ap.add_argument('--preview',action='store_true')
    a=ap.parse_args();root=a.session or Path(input('原 nabu-work 工作目录：').strip().strip('"'));root=root.resolve();p=make_plan(root)
    if a.preview:
        print(json.dumps(dict(allowed_menus=list(p['menus']),updated_menu=sha(p['updated']),original_kernel=p['original'],daily_kernel=NEW,offline_only=True)));return
    lock=root/'installer.lock'
    with lock.open('x') as f:f.write(str(os.getpid()))
    try:update(root,make_plan(root))
    finally:lock.unlink()
if __name__=='__main__':
    try:cli()
    except (ValueError,RuntimeError,KeyError,OSError,EOFError,KeyboardInterrupt) as e:print('已停止：'+str(e),file=sys.stderr);sys.exit(1)
