"""Capture each target's own persistent identity before destructive installation."""
import secrets
import subprocess
import re
from pathlib import Path
from usb_link import query,binary_query
from board_firmware import verified_board
from core import require,save,load,sha,wifi_persist,bt_persist,read_number
from android_radios import radios_off, WIFI_STATE, BT_STATE

def _persist_at(device,base):
    command=f'test -f {base}/wlan/wlan_mac.bin && test -f {base}/bluetooth/.bt_nv.bin && echo yes || echo no'
    raw=query(device,command).strip();require(raw in (b'yes',b'no'),'persist 文件检查回复不完整')
    present=raw==b'yes'
    if present:
        return base,binary_query(device,'cat '+base+'/wlan/wlan_mac.bin',max_bytes=65536),binary_query(device,'cat '+base+'/bluetooth/.bt_nv.bin',size=6,max_bytes=6)
    return None

def persist_files(device):
    for base in ('/mnt/vendor/persist','/persist','/mnt/vendor/persist/persist'):
        result=_persist_at(device,base)
        if result:return result
    if getattr(device,'recovery',False):
        # Some nabu Recoveries omit persist from fstab; `twrp mount /persist`
        # can return success without mounting it. Use a private read-only mount.
        block=query(device,'readlink -f /dev/block/by-name/persist').decode().strip()
        require(re.fullmatch(r'/dev/block/sd[a-f][1-9][0-9]*',block),'Recovery persist 分区链接无效')
        # Each remote invocation owns its random tmpfs mountpoint, even if the reply is
        # lost. It only reads the two identity files, with journal replay disabled.
        script=('set -eu; p='+block+'; test "$(readlink -f /dev/block/by-name/persist)" = "$p"; '
                'case "$(stat -f -c %T /tmp)" in tmpfs|ramfs|rootfs) ;; *) exit 78;; esac; '
                'm=$(mktemp -d /tmp/nabu-persist-ro-XXXXXXXXXX); '
                'finish() { if grep -Fq " $m " /proc/mounts; then umount "$m" || return 1; fi; rmdir "$m"; }; '
                "trap 'rc=$?; trap - EXIT; finish || exit 77; exit \"$rc\"' EXIT; trap 'exit 129' HUP; "
                'mount -t ext4 -o ro,noload "$p" "$m"; ro=0; '
                'while read -r src point fs opts rest; do if [ "$src" = "$p" ] && [ "$point" = "$m" ] && [ "$fs" = ext4 ]; '
                'then case ",$opts," in *,ro,*) ro=1;; esac; fi; done </proc/mounts; test "$ro" = 1; '
                'w="$m/wlan/wlan_mac.bin"; b="$m/bluetooth/.bt_nv.bin"; test -f "$w"; test -f "$b"; '
                'n=$(stat -c %s "$w"); test "$n" -gt 0; test "$n" -le 65536; test "$(stat -c %s "$b")" = 6; '
                'printf "%s\\n" "$n"; cat "$w"; cat "$b"')
        raw=binary_query(device,script,max_bytes=65536+12);header,sep,payload=raw.partition(b'\n')
        require(sep and re.fullmatch(rb'[0-9]{1,5}',header) and 0<int(header)<=65536 and
                len(payload)==int(header)+6,'Recovery persist 只读回执不完整')
        return '/dev/block/by-name/persist (ro,noload)',payload[:-6],payload[-6:]
    raise RuntimeError('persist 地址文件不可读；需挂载本机 persist，不能以 wlan0 当前地址代替。')

def prepare(device,root):
    root=Path(root);out=root/'target-inputs/personalized'
    if (out/'receipt.json').exists():
        receipt=load(out/'receipt.json');require(receipt['device_serial_sha256']==sha(device.serial.encode()),'私有资料属于另一台设备')
        verify(device,root);return receipt
    out.mkdir(parents=True,exist_ok=True)
    firmware=verified_board(root)
    radios_off(device,root)
    base,raw_wifi,raw_bt=persist_files(device)
    # Store just the parsed target addresses; retain digests for the Recovery cross-check.
    wifi=wifi_persist(raw_wifi);bt_display,bt_hci=bt_persist(raw_bt)
    for name,data in [('wifi-mac.bin',wifi),('bluetooth-address-hci.bin',bt_hci)]:
        (out/name).write_bytes(data)
    # Preserve a partially prepared session's own nonce key on a retry.
    key=out/'image4-nonce-key.bin'
    if not key.exists():key.write_bytes(secrets.token_bytes(16))
    fairplay=out/'fairplay-local-key.bin'
    if not fairplay.exists():fairplay.write_bytes(secrets.token_bytes(16))
    soc={k:read_number(device,'cat /sys/devices/soc0/'+filename) for k,filename in [('soc_id','soc_id'),('serial_number','serial_number')]}
    require(soc['soc_id']==339,'目标 SoC 不属于已验证的 nabu SM8150 配置')
    inv=load(root/'device/target/inventory.json')
    require(soc==inv['soc_identity'],'SoC 与本次扫描不同，拒绝混用其他设备资料')
    if load(root/'configs/firmware.json')['product']=='iPad7,3':
        from rtc_clock import capture
        offset,samples=capture(device,query)
        save(out/'rtc-calibration.json',dict(source='host UTC paired with target RTC',samples=samples,rtc_offset_seconds=offset,
            no_device_clock_write=True))
    else:
        samples=[]
        for _ in range(5):
            a,t,b=map(int,query(device,'cat /sys/class/rtc/rtc0/since_epoch; date +%s; cat /sys/class/rtc/rtc0/since_epoch').split())
            if a==b:samples.append(t-a)
        require(samples,'RTC 校准无稳定样本');offset=max(set(samples),key=samples.count)
    save(out/'power-and-identity.json',dict(device='nabu',soc_identity=soc,rtc_offset_seconds=offset))
    (out/'compatibility-label.txt').write_text('NABU'+format(soc['serial_number'],'X')+'\n')
    # Board executables come from the verified package, not the installed Android ROM.
    # Only the Bluetooth address below is personalized. This is not a live chip-version query.
    bt_patch=(firmware/'crbtfw32.tlv').read_bytes()
    save(out/'bluetooth-firmware-version.json',dict(product=hex(int.from_bytes(bt_patch[16:18],'little')),
        rom=hex(int.from_bytes(bt_patch[18:20],'little')),source='verified nabu board package',controller_live_verified=False))
    rmtfs=out/'rmtfs';rmtfs.mkdir(exist_ok=True);rows=[]
    for name in ('modemst1','modemst2','fsg','fsc'):
        path='/dev/block/by-name/'+name;size=read_number(device,'blockdev --getsize64 '+path)
        require(0<size<=16*1024**2,'RMTFS 分区大小异常')
        data=binary_query(device,'dd if='+path+' bs=1048576 2>/dev/null',size=size,max_bytes=size)
        require(len(data)==size,'RMTFS 读取不完整');(rmtfs/(name+'.bin')).write_bytes(data)
        rows.append(dict(partition=name,file=name+'.bin',bytes=size))
    save(rmtfs/'snapshot.json',dict(device='nabu',files=rows,publish=False))
    for script,args,folder in [
        ('prepare_nabu_bluetooth_firmware.py',['--firmware',firmware,'--address-hci',out/'bluetooth-address-hci.bin','--rom-version',out/'bluetooth-firmware-version.json'],'bluetooth'),
        ]:
        if not (out/folder).exists():
            subprocess.run([str(root/'host/python/python.exe'),'-X','utf8',str(root/'tools'/script),*map(str,args),'--output',str(out/folder)],check=True,cwd=root,stdout=subprocess.DEVNULL)
    result=dict(status='local-inputs-prepared',device_serial_sha256=sha(device.serial.encode()),
        sources=dict(wifi=base+'/wlan/wlan_mac.bin',bluetooth=base+'/bluetooth/.bt_nv.bin'),
        parsers=dict(wifi='primary-interface wlan0 / Intf0 / Intf0MacAddress hexadecimal record',bluetooth='6 display-order bytes; reverse for HCI'),
        raw_wifi_sha256=sha(raw_wifi),raw_bt_sha256=sha(raw_bt),
        persistent_addresses_verified=True,radio_off_confirmed=True,device_vendor_files_modified=False,static_firmware_source='verified nabu package',target_vendor_firmware_reads=0)
    save(out/'receipt.json',result)
    info=load(root/'device/target-info.json')
    info['wireless']=dict(wifi_mac=':'.join(f'{x:02x}' for x in wifi),bluetooth_mac=':'.join(f'{x:02x}' for x in bt_display),
        sources=result['sources'],radios_off_confirmed=True,firmware_version=load(out/'bluetooth-firmware-version.json'))
    info['personalization']=dict(source='this target',nonce_key='generated-on-this-session',rtc='Android RTC/UTC samples',
        calibration='this target modemst1/modemst2/fsg/fsc',receipt='target-inputs/personalized/receipt.json')
    save(root/'device/target-info.json',info);return result

def verify(device,root):
    out=Path(root)/'target-inputs/personalized';record=load(out/'receipt.json')
    require(record['device_serial_sha256']==sha(device.serial.encode()),'设备身份变化')
    base,w,b=persist_files(device);wifi=wifi_persist(w);display,hci=bt_persist(b)
    require(wifi==(out/'wifi-mac.bin').read_bytes() and hci==(out/'bluetooth-address-hci.bin').read_bytes(),'持久 MAC 与本机会话不一致')
    require(sha(w)==record['raw_wifi_sha256'] and sha(b)==record['raw_bt_sha256'],'persist 来源内容变化')
    return dict(wifi_matches=True,bluetooth_matches=True,source=base)
