"""Build a target-owned chain without consuming or inventing device receipts."""
import json
from pathlib import Path
from board_firmware import verified_board, modem_resources
import secrets
import shutil
import struct
import sys
import tomllib
from core import require,load,save,sha,digest,kernel_data_uuid_policy

def build(root,profile,ram_gib,*,new_data=False):
    root=Path(root);sys.path.insert(0,str(root/'tools'))
    from board_ram import adt, memory
    make_tree,parse,platform_uuid_from_soc=adt.make_tree,adt.parse,adt.platform_uuid_from_soc
    from nabu_rmtfs_sparse import pack
    from nabu_servreg import encode
    from nabu_storage_layout import geometry,require_kernel_capacity
    PROFILES=memory.PROFILES
    from inspect_early_boot import inspect_chain
    cfg=load(root/'configs/selected-layout.json');require_kernel_capacity(root/profile['kernel'],geometry(cfg))
    uuid_policy=kernel_data_uuid_policy(root/profile['kernel'],cfg,load(root/'configs/nabu-storage-layout.json'))
    pre=load((root/profile['kernel']).with_name('prelink-report.json'))
    loader=load(root/profile['efi']/'build-report.json')
    require(pre['nabu_ram_multirange']['offset']==loader['ram_layout_offset']==0x300 and loader['ram_layout_bytes']==2112,'RAM loader/kernel ABI mismatch')
    firmware=verified_board(root)
    owned=root/'target-inputs/personalized';power=load(owned/'power-and-identity.json')
    btmeta=load(owned/'bluetooth/firmware.json')
    bt={'rampatch':(firmware/'crbtfw32.tlv').read_bytes(),'nvm':(owned/'bluetooth'/btmeta['nvm']).read_bytes(),
        'address-hci':(owned/'bluetooth'/btmeta['address_hci']).read_bytes()}
    require(bt['address-hci']==(owned/'bluetooth-address-hci.bin').read_bytes(),'蓝牙地址与目标 persist 不符')
    modem=modem_resources(firmware)
    modem.update(wlanmdsp=(firmware/'wlanmdsp.mbn').read_bytes(),
                 servreg=encode(root/'firmware/nabu-wireless/servreg'))
    modem['wlfw-qmi']=(1).to_bytes(4,'little');modem['wlfw-msa']=(1).to_bytes(4,'little')
    modem['wlfw-board']=(firmware/'bd_k82c.bin').read_bytes()
    for row in load(owned/'rmtfs/snapshot.json')['files']:modem['rmtfs-'+row['partition']]=pack((owned/'rmtfs'/row['file']).read_bytes())
    gpu={k:(root/'firmware/adreno640'/n).read_bytes() for k,n in [('gmu-firmware','a640_gmu.bin'),('sqe-firmware','a630_sqe.fw'),('zap-metadata','a640_zap.mdt'),('zap-shader','a640_zap.b02')]}
    touchdir=root/'firmware/nabu-touch';touchmeta=load(touchdir/'firmware.json')
    touch={'firmware':(touchdir/touchmeta['firmware']['path']).read_bytes(),'partitions':(touchdir/'partitions.bin').read_bytes(),'crc-bank':(touchdir/'crc-bank.bin').read_bytes()}
    wifi=(owned/'wifi-mac.bin').read_bytes()
    out=root/'output/chain';payload=out/'EFI/Nabu16/Payloads';payload.mkdir(parents=True,exist_ok=True)
    adt_path=payload/'kernel.macho.adt'
    if adt_path.exists():
        _,children=parse(adt_path.read_bytes());seed=next(p for p,_ in children if p['name']==b'chosen\0')['random-seed']
    else:seed=secrets.token_bytes(64)
    adt=make_tree(seed,checkpoint=0,bootstrap=True,wifi_mac=wifi,userland_model=profile.get('userland_model','iPad7,11'),
        userland_serial=(owned/'compatibility-label.txt').read_text().strip(),touch_firmware=touch,
        image4_nonce_key=(owned/'image4-nonce-key.bin').read_bytes(),rtc_offset=power['rtc_offset_seconds'],
        platform_uuid=platform_uuid_from_soc(power['soc_identity']),bluetooth_firmware=bt,modem_firmware=modem,
        bluetooth_transport=True,wlan_native_service=True,gpu_firmware=gpu,memory_size_bytes=ram_gib<<30,
        fairplay_local_key=(owned/'fairplay-local-key.bin').read_bytes() if (owned/'fairplay-local-key.bin').exists() else None).encode()
    require(len(adt)<=16*1024**2,'ADT exceeds loader capacity');adt_path.write_bytes(adt)
    if profile.get('menu_style')=='hackios':
        from hackios_menu import build as build_menu
        menu,default_entry,bootargs_bytes=build_menu((root/profile['menu']).read_text(encoding='utf8'))
        args=next(e for e in tomllib.loads(menu)['entry'] if e['id']=='hackios010-log')['args'].split()
        if new_data:
            receipt=load(root/'data-selected/data-image.json')
            require(all(receipt[k]==cfg['data'][k] for k in ('container_uuid','volume_uuid')) and receipt['image_bytes']==cfg['data']['bytes'] and receipt['host_apfsck_passed'], '新 Data 收据与本轮 UUID 或容量不符')
        shutil.copyfile(root/profile['install_bootstrap'],payload/'bootstrap-install.apfs')
    else:
        menu=(root/profile['menu']).read_text(encoding='utf-8');parsed=tomllib.loads(menu)
        entry=next(e for e in parsed['entry'] if e.get('type')=='xnu')
        words=entry['args'].split();args=[]
        for word in words:
            if word.startswith('nabu-test-package='):word='nabu-test-package='+profile['trial']
            if word.startswith('vm_compression_limit=') and not profile.get('preserve_reference_bootargs'):word='vm_compression_limit='+str(PROFILES[ram_gib]['compression_limit_pages'])
            args.append(word)
        require(len(args)==len({w.split('=')[0] for w in args}),'Duplicate boot option')
        require(len(' '.join(args).encode())+1<=608,'Boot arguments exceed 608-byte limit')
        menu=menu.replace(entry['args'],' '.join(args)).replace(entry['path'],r'\EFI\Nabu16\Payloads\kernel.macho').replace(entry['initrd'],r'\EFI\Nabu16\Payloads\bootstrap.apfs')
        menu=menu.replace(entry['id'],'nabu8796');require(len(parsed['entry'])==2,'Expected current package and Android only')
        default_entry='nabu8796'
        if 'install_bootstrap' in profile:
            # Derive both visible iPadOS entries from the same initialization path.
            # New Data gets the extra r7 seed on its first boot without requiring a second boot.
            normal=tomllib.loads(menu)['entry'][0]
            setup=dict(normal,id='nabu365-setup',title='GPU365 - New Data (Bluetooth + runtime)',initrd=r'\EFI\Nabu16\Payloads\bootstrap-install.apfs')
            fields=('id','title','type','path','initrd','args')
            section='[[entry]]\n'+''.join(k+' = '+json.dumps(setup[k])+'\n' for k in fields)+'\n'
            menu=menu.replace('[[entry]]',section+'[[entry]]',1)
            if new_data:
                receipt=load(root/'data-selected/data-image.json')
                require(all(receipt[k]==cfg['data'][k] for k in ('container_uuid','volume_uuid')) and receipt['image_bytes']==cfg['data']['bytes'] and receipt['host_apfsck_passed'], '新 Data 收据与本轮 UUID 或容量不符')
                menu=menu.replace('default = "nabu8796"','default = "nabu365-setup"');default_entry='nabu365-setup'
            from daily_boot import DAILY,daily_menu
            menu=daily_menu(menu.encode('utf8')).decode('utf8');default_entry=DAILY
            check_menu=tomllib.loads(menu);require(check_menu['boot']['default']==default_entry,'GPU365 default menu mismatch')
            shutil.copyfile(root/profile['install_bootstrap'],payload/'bootstrap-install.apfs')
    (out/'EFI/UniXNU').mkdir(parents=True,exist_ok=True);(out/'EFI/UniXNU/unixnu.toml').write_text(menu,encoding='utf-8')
    for name in ('DarwinBoot.efi','UniXNU.efi'):shutil.copyfile(root/profile['efi']/name,out/'EFI/Nabu16'/name)
    shutil.copyfile(root/profile['kernel'],payload/'kernel.macho');shutil.copyfile(root/profile['bootstrap'],payload/'bootstrap.apfs')
    shutil.copyfile(root/profile['boot'],root/'output'/('boot-'+profile['trial']+'.img'))
    for rel in profile.get('auxiliary',[]):
        folder=root/'output/auxiliary';folder.mkdir(exist_ok=True);shutil.copyfile(root/rel,folder/Path(rel).name)
    _,children=parse(adt);chosen=next(p for p,_ in children if p['name']==b'chosen\0');wlan=next(p for p,_ in children if p['name']==b'wlan\0')
    require(struct.unpack('<Q',chosen['darwinboot-memory-size'])[0]==ram_gib*(1<<30) and struct.unpack('<I',chosen['darwinboot-auto-memory'])[0]==1 and chosen['dram-base']==chosen['dram-size']==bytes(8),'目标 RAM 的 ADT 上限或 UEFI 动态内存设置不同')
    require(chosen['mac-address-wifi0']==wlan['local-mac-address']==wifi,'Wi-Fi ADT mismatch')
    require(chosen['mac-address-bluetooth0']==bt['address-hci'][::-1],'Bluetooth byte order mismatch')
    nvm=bt['nvm'];pos=8;end=8+int.from_bytes(nvm[5:8],'little');found=[]
    while pos<end:
        tag,size=struct.unpack_from('<HH',nvm,pos)
        if tag==2:found.append(nvm[pos+12:pos+12+size])
        pos+=12+size
    require(found==[bt['address-hci']],'Bluetooth NVM tag 2 mismatch')
    check=inspect_chain(out);require(check['adt']['nabu_handoff_inputs_valid'],'Loader handoff invalid')
    save(root/'output/identity-check.json',dict(passed=True,wifi_adt_equal=True,bluetooth_nvm_hci_adt_equal=True,ram_gib=ram_gib,device_tested=False))
    files=[dict(path=p.relative_to(out).as_posix(),bytes=p.stat().st_size,sha256=digest(p)) for p in out.rglob('*') if p.is_file()]
    report=dict(status='assembled-locally-not-deployed',files=files,trial=profile['trial'],ram_gib=ram_gib,
        default_entry=default_entry,bootargs_bytes=len(' '.join(args).encode())+1,data_uuid_policy=uuid_policy,personalized=True,log_prepared=False,device_execution_validated=False)
    save(root/'output/chain-manifest.json',report);return report
