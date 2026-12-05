"""Recovery preflight for rebuilds. Only an idle private read-only menu mount may be released."""
from pathlib import Path
import re,shlex
from core import GIB,load,save,require,sha
from usb_link import query
import recovery_checks as checks

POINT=re.compile(r'/tmp/nabu-menu-[0-9a-f]{32}\Z')
BAD='ESP 仍被使用或不是工具的只读临时挂载；请正常结束占用它的操作，再用原工作目录继续'
META=r'''set -eu
fail() { echo "$1"; exit 71; }
test "$(readlink -f /dev/block/by-name/nabu_esp)" = /dev/block/sda35 || fail "ESP node changed"
test "$(blockdev --getsize64 /dev/block/sda35)" = SIZE_BYTES || fail "ESP size changed"
test "$(cat /sys/class/block/sda35/start)" = START_512 || fail "ESP start changed"
test "$(cat /proc/sys/kernel/random/boot_id)" = BOOT_ID || fail "Recovery boot changed"
holders=$(ls -A /sys/class/block/sda35/holders); test -z "$holders" || fail "ESP has block holders"
dev=$(cat /sys/class/block/sda35/dev)
case "$dev" in ''|*[!0-9:]*) fail "invalid ESP device number";; esac
view() { awk -v d="$dev" '$3==d {print}' "$1"; }
local_view=$(view /proc/self/mountinfo); init_view=$(view /proc/1/mountinfo)
test "$local_view" = "$init_view" || fail "ESP mount views disagree"
# Do not miss a second view of the same filesystem held in a private namespace.
selfns=/proc/self/ns/mnt
ours=$(readlink "$selfns"); test -n "$ours" || fail "cannot identify mount namespace"
fast=0; if test "$selfns" -ef "$selfns" 2>/dev/null; then fast=1; fi
seen=" $ours "
for ns in /proc/[0-9]*/ns/mnt; do
    test -L "$ns" || continue
    if test "$fast" = 1 && test "$ns" -ef "$selfns"; then continue; fi
    procdir=PROC_DIR
    if ! other=$(readlink "$ns"); then
        test -d "$procdir" || continue
        # Kernel threads without a namespace and exited zombies cannot own a userspace mount.
        statline=$(cat "$procdir/stat") || { test ! -d "$procdir" && continue; fail "cannot inspect process state"; }
        rest=${statline##*) }; set -- $rest; test "$#" -ge 7 || fail "invalid process state"
        test "$1" = Z && continue
        test "$(( $7 & 2097152 ))" -ne 0 && continue
        fail "unreadable mount namespace"
    fi
    case "$seen" in *" $other "*) continue;; esac
    foreign=$(view "$procdir/mountinfo") || { test ! -d "$procdir" && continue; fail "unreadable foreign mounts"; }
    test -z "$foreign" || fail "ESP mounted in another namespace"
    seen="$seen$other "
done
'''.replace('PROC_DIR','\u0024{ns%/ns/mnt}')
def geometry(gpt):
    esp=[e for e in gpt.entries if e['name']=='nabu_esp']
    require(len(esp)==1 and esp[0]['index']==35 and gpt.sector==4096,'计划中没有唯一的 35 号 ESP')
    e=esp[0];size=(e['end']-e['start']+1)*gpt.sector
    require(e['start']>0 and size==4*GIB,'ESP 容量或边界与受支持布局不符')
    return e['start']*8,size

def classify(output):
    lines=output.decode().splitlines()
    require(len(lines)>=3 and lines[-1]=='END' and re.fullmatch(r'[0-9]+:[0-9]+',lines[0]),'ESP 挂载读回不完整')
    dev=lines[0];rows=lines[1:-1]
    if rows==['FREE']:return None
    require(len(rows)==1,BAD)
    row=rows[0];fields=row.split();require(' - ' in row and len(fields)>=10,BAD)
    a,b=row.split(' - ',1);pre=a.split();post=b.split()
    require(len(pre)>=6 and len(post)==3 and pre[0].isdigit() and pre[2]==dev and pre[3]=='/' and
            POINT.fullmatch(pre[4]) and {'ro','nosuid','nodev','noexec'}<=set(pre[5].split(',')) and
            'rw' not in pre[5].split(',') and post[:2]==['vfat','/dev/block/sda35'] and
            'ro' in post[2].split(',') and 'rw' not in post[2].split(','),BAD+'：'+fields[4]+' ('+fields[5]+')')
    return (row,pre[0],pre[4])

def meta(d,gpt):
    start,size=geometry(gpt)
    require(d.recovery and d.pin and re.fullmatch(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}',d.pin[-1]),'ESP 核对需要已绑定的本机 Recovery')
    return META.replace('BOOT_ID',d.pin[-1]).replace('SIZE_BYTES',str(size)).replace('START_512',str(start))

def inspect(d,base):
    return classify(query(d,base+'printf "%s\\n" "$dev"; if test -z "$local_view"; then echo FREE; else printf "%s\\n" "$local_view"; fi; echo END',timeout=60))

def guard(base,info):
    row,mid,path=info
    return base+'m='+shlex.quote(path)+'; expected='+shlex.quote(row)+r'''
test "$local_view" = "$expected" || fail "ESP mount changed"
test "$(readlink -f "$m")" = "$m" && test "$(stat -f -c %T /tmp)" = tmpfs || fail "not private tmpfs"
for v in /proc/self/mountinfo /proc/1/mountinfo; do
    rows=$(awk -v m="$m" '$5==m || index($5,m"/")==1 {print}' "$v")
    test "$rows" = "$expected" || fail "ESP mount shadowed or has children"
done
'''

def prepare(d,root,gpt,phase):
    """Called after erase consent and before the write journal. Never retry an uncertain unmount."""
    from daily_boot import MENU,daily_menu
    boot=d.pin[-1] if d.pin else None
    base=meta(d,gpt);info=inspect(d,base)
    if info is None:return
    row,mid,path=info
    checks.fat32_readback(d.read('/dev/block/sda35',0,4096),geometry(gpt)[1])
    cmd=guard(base,info);menu_path=shlex.quote(path+'/'+MENU)
    raw=query(d,cmd+'n=$(stat -c %s '+menu_path+'); test "$n" -gt 0 && test "$n" -lt 16000 || exit 71; cat '+menu_path,timeout=60)
    try:
        if b'nabu-test-package=hackios010' in raw:
            from hackios_menu import verify_installed
            verify_installed(raw)
        else:daily_menu(raw.replace(b'kernel-daily-r14.macho',b'kernel.macho'))
    except (ValueError,KeyError,RuntimeError,IndexError,AttributeError,TypeError) as e:raise RuntimeError('临时挂载中没有可确认的部署菜单；不卸载') from e
    # A different updater can still be working between two file reads. Exclude
    # this command's own ancestors; a normal umount separately enforces live VFS references.
    active=r'''
me=$$; own=' '
while test "$me" -gt 1; do
    own="$own$me "; me=$(awk '$1=="PPid:"{print $2}' "/proc/$me/status"); test -n "$me" || exit 71
done
for p in /proc/[0-9]*; do
    id=PROC_ID
    case "$own" in *" $id "*) continue;; esac
    if grep -Fq "$m" "$p/cmdline" 2>/dev/null; then fail "another process uses the ESP mount path"
    else rc=$?; test "$rc" = 1 || test ! -d "$p" || fail "cannot verify active ESP users"; fi
done
'''.replace('PROC_ID','\u0024{p##*/}')
    refs=r'''
for p in /proc/[0-9]*; do
    for l in "$p/cwd" "$p/root"; do
        test -L "$l" || continue
        v=$(readlink "$l" 2>/dev/null) || { test ! -e "$l" && continue; fail "unreadable process path"; }
        case "$v" in "$m"|"$m"/*) fail "ESP used as process working directory or root";; esac
    done
    set -- "$p"/fdinfo/[0-9]*
    test -e "$1" || continue
    if grep -qsE '^mnt_id:[[:space:]]+MOUNT_ID$' "$@"; then fail "open file on ESP"
    else rc=$?; if test "$rc" != 1; then
        for fd in "$@"; do
            test -e "$fd" || continue
            if grep -qE '^mnt_id:[[:space:]]+MOUNT_ID$' "$fd" 2>/dev/null; then fail "open file on ESP"
            else rc=$?; test "$rc" = 1 || test ! -e "$fd" || fail "unreadable file references"; fi
        done
    fi; fi
done
'''.replace('MOUNT_ID',mid)
    require(query(d,cmd+active+refs+'echo READY',timeout=90).strip()==b'READY','ESP 使用情况未确认；不卸载')
    stamp=Path(root)/'esp-preflight'/(boot+'-'+mid+'.json')
    note=dict(boot_id=boot,mount_id=mid,path=path,phase=phase,menu_sha256=sha(raw))
    require(not stamp.exists() or load(stamp).get('status')=='refused-busy','同次启动的这个挂载已有卸载记录且仍然存在；不自动重发')
    save(stamp,dict(note,status='release-about-to-send'))
    print('正在正常释放工具留下的只读 ESP 挂载：'+path,flush=True)
    result=d.shell(cmd+active+'sum=$(sha256sum '+menu_path+'); test "\u0024{sum%% *}" = '+sha(raw)+' || exit 71; '
                   'if umount "$m"; then echo RELEASED; else echo REFUSED; fi',timeout=120)
    if result.splitlines()[-1:]==[b'REFUSED']:
        save(stamp,dict(note,status='refused-busy'))
        raise RuntimeError('内核拒绝普通卸载，ESP 仍被使用；未强制卸载，请正常结束占用后再继续')
    require(result.strip()==b'RELEASED' and inspect(d,base) is None,'原 ESP 挂载未确认释放；不继续或重发')
    save(stamp,dict(note,status='released-and-verified'))

