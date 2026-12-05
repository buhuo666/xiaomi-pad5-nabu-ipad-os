"""Offline checks: no real ADB/Fastboot calls and no device writes."""
from pathlib import Path
import hashlib
import json
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import itertools
import copy
import argparse
import contextlib
import io
from unittest.mock import patch
import uuid
import zlib

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'installer'),str(ROOT/'tools')]
from core import *
from gpt_codec import GPT
import identity
import deploy
import assemble
import main
import resources
import resource_progress
import fetch_full_ipsw
import import_system
import zipfile

WORK=ROOT.parent/'installer-validation';WORK.mkdir(exist_ok=True)

def fixture(disk_gib=128,usernum=31,count=128,unused_residue=False,blocks=4,windows=False,first=6,multiboot=False):
    sector=4096;total=disk_gib*GIB//sector
    table=bytearray(count*128)
    def entry(index,name,start,end):
        p=(index-1)*128;table[p:p+16]=uuid.UUID('0fc63daf-8483-4772-8e79-3d69d8477de4').bytes_le
        table[p+16:p+32]=uuid.uuid4().bytes_le;struct.pack_into('<QQQ',table,p+32,start,end,0)
        table[p+56:p+56+len(name)*2]=name.encode('utf-16-le')
    entry(1,'metadata',256,4095);entry(23,'super',4096,8*GIB//sector-1)
    user_start=(80 if windows else 8)*GIB//sector
    entry(usernum,'userdata',user_start,total-2-blocks)
    if windows:entry(32,'mindowswin',8*GIB//sector,user_start-1)
    if multiboot:
        entry(31,'linux',8*GIB//sector,32*GIB//sector-1)
        entry(32,'windows',32*GIB//sector,64*GIB//sector-1)
        entry(33,'shared',64*GIB//sector,user_start-1)
    if unused_residue:
        # Unused TypeGUID with stale GUID, nonsensical LBAs and name; not an active extent.
        p=2*128;table[p+16:p+32]=uuid.uuid4().bytes_le
        struct.pack_into('<QQ',table,p+32,0xffffffffffffffff,0)
        table[p+56:p+66]='stale'.encode('utf-16-le')
    guid=uuid.uuid4().bytes_le
    def header(here,other,at):
        b=bytearray(sector);struct.pack_into('<8sIIIIQQQQ16sQIII',b,0,b'EFI PART',0x10000,92,0,0,here,other,first,total-2-blocks,guid,at,count,128,zlib.crc32(table))
        struct.pack_into('<I',b,16,zlib.crc32(b[:92]));return bytes(b)
    mbr=bytearray(sector);mbr[450]=0xee;mbr[510:512]=b'\x55\xaa'
    padded=table+bytes(blocks*sector-len(table))
    return GPT(bytes(mbr)+header(1,total-1,2)+padded,bytes(padded)+header(total-1,1,total-1-blocks),sector,total)

class GeometryTests(unittest.TestCase):
    def test_vendor_96_entry_table_uses_actual_backup_lba(self):
        from gpt_codec import read_gpt
        g=fixture(count=96,blocks=3)
        def reader(lba,n):
            if lba==1:return g.primary[4096:8192]
            if lba==g.total-1:return g.backup[-4096:]
            if lba==0:return g.primary[:n*4096]
            if lba==g.total-4:return g.backup[:n*4096]
            self.fail('Unexpected GPT read')
        actual=read_gpt(reader,4096,g.total)
        self.assertEqual(actual.primary,g.primary);self.assertEqual(actual.backup,g.backup)
        self.assertEqual(actual.h['blocks'],3)
    def test_reinstall_preserves_every_gpt_byte_and_android_size(self):
        old,_=split_userdata(fixture(),64)
        new,plan=rebuild_layout(old,64)
        self.assertEqual((new.primary,new.backup),(old.primary,old.backup))
        self.assertFalse(plan['changes_gpt']);self.assertFalse(plan['format_android'])
        self.assertEqual(plan['old_userdata_bytes'],plan['new_userdata_bytes'])
    def test_reinstall_rejects_capacity_change(self):
        old,_=split_userdata(fixture(256),128)
        with self.assertRaisesRegex(RuntimeError,'不改变分区'):rebuild_layout(old,64)
    def test_shrinking_returns_all_bytes_to_android_and_preserves_windows(self):
        old,_=split_userdata(fixture(512,windows=True),128)
        new,plan=rebuild_layout(old,64,resize=True)
        self.assertEqual(plan['android_bytes_returned'],64*GIB)
        self.assertEqual(plan['new_userdata_bytes']-plan['old_userdata_bytes'],64*GIB)
        self.assertEqual(old.table[31*128:32*128],new.table[31*128:32*128])
        a={e['name']:e for e in new.entries}
        self.assertEqual(a['userdata']['end']+1,a['nabu_esp']['start'])
        self.assertEqual(a['nabu_esp']['end']+1,a['nabu_system']['start'])
    def test_growing_takes_exact_bytes_from_android(self):
        old,_=split_userdata(fixture(512),64)
        _,plan=rebuild_layout(old,256,resize=True)
        self.assertEqual(plan['android_bytes_taken'],192*GIB)
        with self.assertRaisesRegex(RuntimeError,'16GiB'):rebuild_layout(old,512,resize=True)
    def test_rebuild_confirmation_distinguishes_both_erase_scopes(self):
        for mode,scope in [('reinstall','保留 Android 数据及分区'),('resize','清空 Android 与 iPadOS')]:
            def answer(q):
                for token in (scope,'TEST','64 GiB','输入 yes'):self.assertIn(token,q)
                return 'yes'
            with self.subTest(mode=mode):
                r=confirm_rebuild('TEST',64,mode,answer)
                self.assertEqual((r['mode'],r['device_serial_sha256'],r['total_gib']),(mode,sha(b'TEST'),64))
                with self.assertRaises(RuntimeError):confirm_rebuild('TEST',64,mode,lambda q:'')
    def test_old_log_geometry_from_legacy_and_dynamic_headers(self):
        from install_ipados_windows import root_header
        from nabu_storage_layout import select_layout
        cfg=load(ROOT/'configs/nabu-storage-layout.json')
        self.assertFalse(deploy.old_storage(root_header(cfg),60*GIB).dynamic)
        dynamic=select_layout(cfg,128)
        self.assertEqual(deploy.old_storage(root_header(dynamic),124*GIB).reserved_offset,123*GIB)
        bad=bytearray(root_header(cfg));bad[20]^=1
        with self.assertRaisesRegex(RuntimeError,'校验失败'):deploy.old_storage(bytes(bad),60*GIB)
    def test_unused_type_guid_allows_residual_fields_without_creating_partition(self):
        old=fixture(unused_residue=True)
        self.assertEqual(old.unused_entries_with_residual_bytes,[3])
        self.assertNotIn(3,[e['index'] for e in old.entries])
        new,_=split_userdata(old,64)
        self.assertEqual(old.table[256:384],new.table[256:384])
        self.assertEqual(new.unused_entries_with_residual_bytes,[3])
    def test_unused_residue_still_covered_by_crc(self):
        old=fixture(unused_residue=True);p=bytearray(old.primary);p[8192+256+56]^=1
        with self.assertRaisesRegex(ValueError,'CRC|copy'):GPT(bytes(p),old.backup,4096,old.total)
    def test_stock31_and_modified34_capacity_matrix(self):
        for usernum in (31,34):
            for disk,total in ((128,32),(128,64),(256,128),(512,256),(1024,512)):
                with self.subTest(userdata=usernum,disk=disk,total=total):
                    old=fixture(disk,usernum);new,plan=split_userdata(old,total)
                    self.assertEqual(plan['userdata_number'],usernum)
                    names={e['name']:e for e in new.entries}
                    self.assertEqual(names['nabu_esp']['index'],35);self.assertEqual(names['nabu_system']['index'],36)
                    self.assertEqual((names['nabu_esp']['end']-names['nabu_esp']['start']+1)*4096,4*GIB)
                    self.assertEqual(names['userdata']['end']+1,names['nabu_esp']['start'])
                    self.assertEqual(names['nabu_esp']['end']+1,names['nabu_system']['start'])
                    self.assertEqual(old.primary[:4096],new.primary[:4096])
                    self.assertGreaterEqual(plan['new_userdata_bytes'],16*GIB)
    def test_too_large_rejected(self):
        with self.assertRaises(RuntimeError):split_userdata(fixture(),128)
    def test_stock32_entry_table_expands_only_inside_reserved_metadata(self):
        old=fixture(count=32);new,plan=split_userdata(old,64)
        self.assertEqual(new.h['count'],128);self.assertEqual(len(old.primary),len(new.primary))
        self.assertEqual(old.h['first'],new.h['first']);self.assertEqual(old.h['last'],new.h['last'])
        self.assertEqual(plan['original_gpt_entry_count'],32)
    def test_compact_gpt_preserves_multiboot_and_both_metadata_extents(self):
        from gpt_codec import read_gpt
        for count,blocks in ((64,2),(96,3),(128,4)):
            with self.subTest(count=count):
                old=fixture(512,usernum=34,count=count,blocks=blocks,first=blocks+2,windows=True,multiboot=True)
                new,plan=split_userdata(old,64)
                self.assertEqual((new.h['count'],new.h['first'],new.h['last']),(count,old.h['first'],old.h['last']))
                tail=new.total-1-blocks
                def read(lba,n):
                    data,off=(new.primary,lba) if lba<tail else (new.backup,lba-tail)
                    return data[off*4096:(off+n)*4096]
                checked=read_gpt(read,4096,new.total)
                self.assertEqual((len(checked.primary),len(checked.backup)),(len(old.primary),len(old.backup)))
                self.assertEqual(checked.table[:33*128],old.table[:33*128])
                self.assertEqual(checked.table[36*128:],old.table[36*128:])
                self.assertEqual([(x['index'],x['name']) for x in checked.entries[-3:]],[(34,'userdata'),(35,'nabu_esp'),(36,'nabu_system')])
                self.assertEqual(plan['old_userdata_bytes']-plan['new_userdata_bytes'],64*GIB+((next(x['end']+1 for x in old.entries if x['name']=='userdata')*4096)%(1<<20)))
    def test_no_room_or_occupied_backup_padding_refuses_expansion(self):
        with self.assertRaisesRegex(RuntimeError,'容不下'):split_userdata(fixture(count=32,blocks=1,first=3),64)
        old=fixture(count=32,blocks=2,first=4)
        self.assertEqual(split_userdata(old,64)[0].h['count'],64)
        raw=bytearray(old.backup);raw[len(old.table)]=1
        with self.assertRaisesRegex(RuntimeError,'非零'):split_userdata(GPT(old.primary,bytes(raw),4096,old.total),64)
    def test_too_small_rejected(self):
        with self.assertRaises(RuntimeError):split_userdata(fixture(),31)
    def test_existing_install_never_repartitioned(self):
        new,_=split_userdata(fixture(),64)
        with self.assertRaisesRegex(RuntimeError,'已存在'):split_userdata(new,64)
    def test_bad_crc_rejected(self):
        old=fixture();p=bytearray(old.primary);p[4096+17]^=1
        with self.assertRaises(ValueError):GPT(bytes(p),old.backup,4096,old.total)
    def test_confirmation_bound_to_device_size(self):
        for answer in ('','  ','y','no','yes please','ERASE TEST 64GiB'):
            with self.assertRaises(RuntimeError):confirm_erase('TEST',64,lambda q:answer)
        with self.assertRaises(RuntimeError):confirm_erase('TEST',64,lambda q:(_ for _ in ()).throw(EOFError()))
        for answer in ('yes',' YES '):
            r=confirm_erase('TEST',64,lambda q:answer)
            self.assertEqual((r['device_serial_sha256'],r['total_gib']),(sha(b'TEST'),64))
    def test_gpu359_rejects_dynamic_before_any_gpt_write(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:
            p=Path(d);(p/'configs').mkdir();shutil.copy2(ROOT/'configs/nabu-storage-layout.json',p/'configs/nabu-storage-layout.json')
            with self.assertRaisesRegex(RuntimeError,'仅支持固定'):main.plan_layout(p,load(ROOT/'configs/deployment-profiles.json')['GPU359'],128)
            self.assertFalse((p/'gpt/after').exists())

class IdentityTests(unittest.TestCase):
    def test_actual_wlan0_persist_format(self):
        for raw in (b'wlan0=001122334455',b'wlan0=001122334455\n',b'wlan0=001122334455\r\n'):
            self.assertEqual(wifi_persist(raw),bytes.fromhex('001122334455'))
    def test_multiple_primary_aliases_and_secondary_only_rejected(self):
        for raw in (b'wlan0=001122334455\nIntf0=00aabbccddee',b'wlan1=001122334455',b'RandomizedMacAddress=001122334455'):
            with self.assertRaises(RuntimeError):wifi_persist(raw)

class ResourceReuseTests(unittest.TestCase):
    def test_verified_sibling_reused_without_downloading(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:
            base=Path(d);old=base/'old';new=base/'new'
            cfg=dict(build='20F66',product='iPad7,11',buildmanifest_sha256='a'*64)
            row=dict(filename='20F66-OS.apfs',bytes=4,sha256=sha(b'test'))
            for folder in (old,new):
                save(folder/'configs/firmware.json',cfg)
                save(folder/'system/transfer-files.template.json',dict(files=[row]))
            (old/'system/20F66-OS.apfs').write_bytes(b'test')
            save(old/'system/import-receipt.json',dict(status='extracted-and-verified',build='20F66',product='iPad7,11',system_files=[row]))
            result=resources.reuse_verified_system(new)
            self.assertEqual(result['status'],'ready')
            self.assertEqual((new/'system/20F66-OS.apfs').read_bytes(),b'test')
            self.assertTrue((old/'system/20F66-OS.apfs').is_file())
    def test_wrong_build_or_incomplete_source_is_not_reused(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:
            base=Path(d);old=base/'old';new=base/'new'
            cfg=dict(build='20F66',product='iPad7,11',buildmanifest_sha256='a'*64)
            row=dict(filename='20F66-OS.apfs',bytes=4,sha256=sha(b'test'))
            for folder in (old,new):
                save(folder/'configs/firmware.json',cfg)
                save(folder/'system/transfer-files.template.json',dict(files=[row]))
            (old/'system/20F66-OS.apfs').write_bytes(b'tes')
            save(old/'system/import-receipt.json',dict(status='extracted-and-verified',build='20F66',product='iPad7,11',system_files=[row]))
            self.assertIsNone(resources.reuse_verified_system(new))
            self.assertFalse((new/'system/20F66-OS.apfs').exists())

class RemainingIdentityTests(unittest.TestCase):
    def test_persist_not_current_random_address(self):
        raw=b'Intf0=001122334455';random_mac=bytes.fromhex('02aabbccddee')
        self.assertEqual(wifi_persist(raw),bytes.fromhex('001122334455'));self.assertNotEqual(wifi_persist(raw),random_mac)
    def test_expanded_wifi_key(self):self.assertEqual(wifi_persist(b'Intf0MacAddress=001122334455\n'),bytes.fromhex('001122334455'))
    def test_unknown_wifi_formats_not_guessed(self):
        for raw in (b'001122334455',b'RandomizedMacAddress=001122334455',b'Intf0=001122334455\nIntf0=00aabbccddee',b'Intf0=ffffffffffff'):
            with self.assertRaises((RuntimeError,UnicodeError)):wifi_persist(raw)
    def test_bt_byte_order(self):
        display,hci=bt_persist(bytes.fromhex('001122334456'))
        self.assertEqual(display,bytes.fromhex('001122334456'));self.assertEqual(hci,bytes.fromhex('564433221100'))
    def test_bt_unknown_record_rejected(self):
        with self.assertRaises(RuntimeError):bt_persist(b'unknown record')
    def test_radios_disabled_before_source_reads(self):
        commands=[]
        class Device:
            serial='unit';recovery=False;pin=('unit','hw','_a','soc',False,'boot')
            def disable_android_radio(self,name):return self.shell('svc '+name+' disable')
            def shell(self,cmd,**kw):
                commands.append(cmd)
                if cmd==identity.WIFI_STATE:return (b'Wifi is disabled' if 'svc wifi disable' in commands else b'Wifi is enabled')+b'\nNABU_RADIO_RC=0\n'
                if cmd==identity.BT_STATE:return (b'state: OFF' if 'svc bluetooth disable' in commands else b'state: ON')+b'\nNABU_RADIO_RC=0\n'
                return b''
        with tempfile.TemporaryDirectory(dir=WORK) as d:
            r=identity.radios_off(Device(),Path(d));self.assertTrue(r['wifi_off'] and r['bluetooth_off'])
        self.assertIn('svc wifi disable',commands);self.assertIn('svc bluetooth disable',commands)
    def test_radio_setting_alone_is_not_confirmation(self):
        class Device:
            serial='unit';recovery=False;pin=('unit','hw','_a','soc',False,'boot')
            def shell(self,cmd,**kw):return b'0\nNABU_RADIO_RC=0\n'
        import itertools
        with tempfile.TemporaryDirectory(dir=WORK) as d,patch('usb_link.time.monotonic',side_effect=itertools.count(0,121).__next__),patch('builtins.input',return_value='0'):
            with self.assertRaisesRegex(RuntimeError,'按选择终止'):identity.radios_off(Device(),Path(d))
            self.assertFalse((Path(d)/'target-inputs/radio-off.json').exists())

class WorkflowTests(unittest.TestCase):
    def test_local_receipt_sharing_violation_does_not_repeat_stage(self):
        with tempfile.TemporaryDirectory(dir=WORK) as tmp:
            journal=Journal(tmp);calls=[];locks=[];original=Path.replace
            def replace(path,target):
                if not locks:
                    locks.append(1);e=PermissionError('temporary sharing violation');e.winerror=32;raise e
                return original(path,target)
            with patch.object(Path,'replace',replace):
                journal.step('example',lambda:calls.append(1),destructive=True)
            self.assertEqual(calls,[1]);self.assertEqual(load(Path(tmp)/'deployment-state.json')['steps']['example']['status'],'done')

    def test_destructive_stage_never_repeated_after_failure(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:
            j=Journal(d);calls=[]
            def fail():calls.append(1);raise RuntimeError('USB disconnected after write')
            with self.assertRaises(RuntimeError):j.step('write-gpt',fail,True)
            with self.assertRaisesRegex(RuntimeError,'禁止自动重试'):Journal(d).step('write-gpt',fail,True)
            self.assertEqual(calls,[1])
    def test_finished_stage_not_reexecuted(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:
            j=Journal(d);j.step('write-gpt',lambda:{'verified':True},True)
            self.assertTrue(j.step('write-gpt',lambda:self.fail('repeated'),True)['verified'])
    def test_target_change_rejected(self):
        def runner(*args,**kwargs):return subprocess.CompletedProcess(args,0,b'List of devices attached\nOTHER\tdevice\n',b'')
        with patch('usb_link.time.monotonic',side_effect=itertools.count(0,121).__next__),patch('usb_link.choose',side_effect=lambda reason:(_ for _ in ()).throw(RuntimeError(reason))),self.assertRaisesRegex(RuntimeError,'不同'):Transport(ROOT,'EXPECTED',runner).select()
    def test_recovery_adb_state_accepted_only_in_recovery(self):
        def runner(*args,**kwargs):return subprocess.CompletedProcess(args,0,b'List of devices attached\nTEST\trecovery\n',b'')
        d=Transport(ROOT,'TEST',runner)
        with patch('usb_link.time.monotonic',side_effect=itertools.count(0,121).__next__),patch('builtins.input',return_value='0'),self.assertRaises(RuntimeError):d.select()
        d.recovery=True;self.assertEqual(d.select(),'TEST')
    def test_fastboot_stderr_and_locked_status(self):
        def runner(args,**kwargs):return subprocess.CompletedProcess(args,0,b'TEST\tfastboot\n' if args[-1]=='devices' else b'',b'(bootloader) unlocked: no\nFinished.\n')
        d=Transport(ROOT,'TEST',runner);self.assertEqual(d.getvar('unlocked'),'no')
    def test_failed_backup_write_never_reaches_primary(self):
        with tempfile.TemporaryDirectory(dir=WORK) as folder:
            root=Path(folder);old=fixture();new,_=split_userdata(old,64)
            deploy.save_gpt(root,old,'before');deploy.save_gpt(root,new,'after');calls=[]
            class W:
                def __init__(self,*a):pass
                def bytes(self,data,path,off,limit):calls.append(off);raise RuntimeError('readback failed')
            with patch.multiple(deploy,assert_recovery=lambda *a:None,same_gpt=lambda *a:None,Writer=W),patch('recovery_usb.recheck',lambda *a:None):
                with self.assertRaises(RuntimeError):deploy.write_gpt(object(),root)
            self.assertEqual(calls,[(old.total-5)*4096])
    def test_adb_commands_explicitly_bound(self):
        seen=[]
        def runner(args,**kw):
            seen.append(args);token=re.search(r'NABU_RC_[a-f0-9]{32}',args[-1])[0]
            return subprocess.CompletedProcess(args,0,b'uid=0\n'+token.encode()+b':0\n',b'')
        d=Transport(ROOT,'SERIAL',runner);d.query('id')
        self.assertEqual(seen[0][1:4],['-s','SERIAL','exec-out'])

    def _wizard(self,root,resource_error=False,decline=False,mode='fresh',old_log_failure=False,legacy=False,esp_busy=None,repair_resume=False,payload_resume=False):
        events=[];j=Journal(root);j.data.update(profile_name='GPU365',profile=load(ROOT/'configs/deployment-profiles.json')['GPU365']);j.flush()
        (root/'configs').mkdir();cfg=load(ROOT/'configs/recovery-profiles.json');save(root/'configs/recovery-profiles.json',cfg)
        rec=root/cfg['14'];rec.parent.mkdir(parents=True);os.link(ROOT/cfg['14'],rec)
        inv=dict(adb_serial='TEST',hardware_serial='TEST',ram_gib=6,properties={'ro.product.model':'Pad5','ro.build.version.release':'14','ro.boot.slot_suffix':'_a'})
        plan=dict(total_gib=64,old_userdata_bytes=120*GIB,new_userdata_bytes=56*GIB,data_gib=49,ram_gib=6,
                  mode=mode,format_android=mode!='reinstall',changes_gpt=mode!='reinstall',
                  previous_logs_must_be_backed_up=False)
        if legacy:
            plan['previous_logs_must_be_backed_up']=True
            j.data['install_mode']=mode
            j.step('plan',lambda:plan)
        save(root/'partition-plan.json',plan)
        class Device:
            def __init__(self,*a):self.serial=None
            def mode(self):return 'recovery'
            def wait_recovery(self):
                events.append('recovery-ready')
                if getattr(self,'expected_boot',None)=='new-repair-boot':events.append('repair-boot-bound')
        def record(name,value):
            def f(*a,**kw):
                if name=='assemble':self.assertIs(kw.get('new_data'),True)
                events.append(name);return value
            return f
        def resources_ready(*a):
            events.append('resources-ready')
            if resource_error:raise RuntimeError('Download failed')
            return {'status':'ready'}
        def confirm(*a):
            events.append('confirm')
            fn=confirm_erase if mode=='fresh' else confirm_rebuild
            return fn(*a,prompt=lambda _:'' if decline else 'yes')
        def clear_old(*a):
            events.append('clear-old')
            if old_log_failure:raise RuntimeError('Old log readback changed')
            return {}
        def esp_preflight(d,root,table,phase):
            events.append('esp-check:'+phase)
            if esp_busy==phase:raise RuntimeError('busy ESP')
        args=argparse.Namespace(session=root,profile='GPU365',total_gib=64,plan_only=False,prepare_only=False,no_boot=False,
            ipsw=None,proxy='unused',recovery=None,mode=mode)
        with patch.multiple(main,provision=lambda *a:j,launch_resources=record('background-start',None),Transport=Device,
            existing_installation=lambda *a:None if mode=='fresh' else {'partitions':[]},
            scan=record('scan',inv),plan_layout=record('plan',plan),permissions_roundtrip=record('permissions',{}),
            wait_resources=resources_ready,recovery_boot=record('recovery-boot',{}),final_boot=record('boot',{}),
            display_plan=record('show-plan',None),confirm_erase=confirm,confirm_rebuild=confirm),\
            patch('main.subprocess.run',side_effect=record('data-bundle',None)),\
            patch('main.identity.prepare',side_effect=record('identity',{})),\
            patch('main.assemble.build',side_effect=record('assemble',{})),\
            patch.multiple(deploy,assert_recovery=lambda *a:None,same_gpt=lambda *a:None,saved_gpt=lambda *a:None,
                prepare_rebuild_esp=esp_preflight,
                offline_userdata=record('offline',None),arm_gpt_write=lambda *a:record('write-gpt',{}),prepare_android_format=record('format-offline',None),
                backup_old_installation=record('backup-old',{}),clear_old_logs=clear_old,
                format_android_esp=record('format',{}),write_payloads=record('payloads',{}),write_esp=record('esp',{})),\
            patch('main.recovery_checks.format_ready',side_effect=record('nodes-verified',None)),contextlib.redirect_stdout(io.StringIO()):
            if resource_error or decline or old_log_failure or esp_busy:
                with self.assertRaises(RuntimeError):main.start(args)
            else:main.start(args)
            if payload_resume:
                old_format=copy.deepcopy(j.data['steps']['format'])
                old_gpt=copy.deepcopy(j.data['steps'].get('write-gpt'))
                old_consent=(root/'erase-consent.json').read_bytes()
                old_plan=(root/'partition-plan.json').read_bytes()
                for k in ('esp-write','temporary-boot'):j.data['steps'].pop(k)
                j.data['steps']['payload-write']={'status':'failed','error':'original host ADB failure'}
                events.clear()
                with patch('payload_resume.recovered_payload',return_value=True),patch('main.recovery_checks.capability'):
                    main.start(args)
                self.assertEqual(j.data['steps']['format'],old_format)
                self.assertEqual(j.data['steps'].get('write-gpt'),old_gpt)
                self.assertEqual((root/'erase-consent.json').read_bytes(),old_consent)
                self.assertEqual((root/'partition-plan.json').read_bytes(),old_plan)
                self.assertEqual(j.data['steps']['payload-write'],{'status':'failed','error':'original host ADB failure'})
            if repair_resume:
                original_gpt=copy.deepcopy(j.data['steps']['write-gpt'])
                original_recovery=copy.deepcopy(j.data['steps']['recovery-refresh'])
                for k in ('payload-write','esp-write','temporary-boot'):j.data['steps'].pop(k)
                j.data['steps']['format']={'status':'failed','error':'original refusal'}
                j.data['steps']['format-repair-enter']={'status':'done','result':{'boot_id':'new-repair-boot'}}
                selection=load(root/'recovery-selection.json')
                save(root/'recovery-usb/format-repair-enter',dict(phase='verified',image_sha256=selection['sha256'],boot_id='new-repair-boot'))
                events.clear()
                with patch('format_busy.recovered_format',return_value=True),patch('main.recovery_checks.capability'):
                    main.start(args)
                self.assertEqual(j.data['steps']['write-gpt'],original_gpt)
                self.assertEqual(j.data['steps']['recovery-refresh'],original_recovery)
                self.assertEqual(j.data['steps']['format'],{'status':'failed','error':'original refusal'})
        return events

    def test_payload_repair_continues_each_mode_without_gpt_format_or_payload_replay(self):
        for mode in ('fresh','reinstall','resize'):
            with self.subTest(mode=mode),tempfile.TemporaryDirectory(dir=WORK) as d:
                e=self._wizard(Path(d),mode=mode,payload_resume=True)
            self.assertTrue(set(e).isdisjoint(('write-gpt','format','payloads','confirm','recovery-boot','backup-old','clear-old')))
            self.assertEqual(e.count('esp'),1);self.assertEqual(e.count('boot'),1)

    def test_resume_after_repair_uses_new_boot_and_skips_completed_gpt_format(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:events=self._wizard(Path(d),mode='resize',repair_resume=True)
        self.assertIn('repair-boot-bound',events)
        self.assertTrue(set(events).isdisjoint(('recovery-boot','write-gpt','format','format-offline','confirm')))
        self.assertEqual(events.count('payloads'),1);self.assertEqual(events.count('esp'),1);self.assertEqual(events.count('boot'),1)

    def test_wizard_successful_order_confirmation_before_partition(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:events=self._wizard(Path(d))
        for a,b in [('background-start','scan'),('scan','permissions'),('permissions','identity'),('resources-ready','assemble'),
                    ('assemble','confirm'),('show-plan','confirm'),('confirm','offline'),('offline','write-gpt'),('write-gpt','format'),('format','payloads'),('payloads','esp'),('esp','boot')]:
            self.assertLess(events.index(a),events.index(b),(a,b,events))
        self.assertEqual(events.count('boot'),1)
        self.assertLess(events.index('nodes-verified'),events.index('format-offline'))
        self.assertLess(events.index('format-offline'),events.index('format'))
        self.assertNotIn('backup-old',events);self.assertNotIn('clear-old',events)
    def test_download_failure_never_prompts_or_partitions(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:events=self._wizard(Path(d),resource_error=True)
        self.assertNotIn('confirm',events);self.assertNotIn('write-gpt',events)
    def test_declined_confirmation_never_partitions(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:events=self._wizard(Path(d),decline=True)
        self.assertIn('confirm',events);self.assertNotIn('write-gpt',events)
    def test_busy_esp_stops_before_backup_gpt_or_android_format(self):
        cases=[('reinstall','format',('backup-old','clear-old','format','payloads')),('resize','gpt',('offline','write-gpt','format')),
               ('resize','format',('format-offline','format','payloads')),('fresh','esp-write',('esp','boot'))]
        for mode,stage,forbidden in cases:
            with self.subTest(mode=mode,stage=stage),tempfile.TemporaryDirectory(dir=WORK) as d:
                e=self._wizard(Path(d),mode=mode,esp_busy=stage)
                self.assertLess(e.index('confirm'),e.index('esp-check:'+stage));self.assertTrue(set(e).isdisjoint(forbidden))
        for mode in ('fresh','reinstall','resize'):
            with tempfile.TemporaryDirectory(dir=WORK) as d:e=self._wizard(Path(d),mode=mode,decline=True)
            self.assertFalse(any(v.startswith('esp-check:') for v in e))
    def test_reinstall_skips_backups_and_preserves_android_and_gpt(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:
            root=Path(d);events=self._wizard(root,mode='reinstall')
            self.assertIs(load(root/'erase-consent.json')['old_installation_backup_required'],False)
            self.assertFalse({'old-install-backup','old-log-clear','write-gpt'}.intersection(Journal(root).data['steps']))
            self.assertFalse((root/'old-install-backup').exists())
        self.assertNotIn('format-offline',events)
        self.assertNotIn('write-gpt',events);self.assertNotIn('offline',events)
        self.assertNotIn('backup-old',events);self.assertNotIn('clear-old',events)
        self.assertLess(events.index('confirm'),events.index('format'))
        self.assertLess(events.index('format'),events.index('payloads'))
    def test_resize_confirms_then_partitions_without_reading_old_esp_or_logs(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:
            root=Path(d);events=self._wizard(root,mode='resize')
            self.assertIs(load(root/'erase-consent.json')['old_installation_backup_required'],False)
            self.assertFalse({'old-install-backup','old-log-clear'}.intersection(Journal(root).data['steps']))
        self.assertNotIn('backup-old',events);self.assertNotIn('clear-old',events)
        for a,b in [('confirm','offline'),('offline','write-gpt'),('write-gpt','format'),('format','payloads')]:
            self.assertLess(events.index(a),events.index(b))
    def test_resize_decline_or_empty_input_creates_no_writes_or_consent(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:
            root=Path(d);events=self._wizard(root,mode='resize',decline=True)
            self.assertFalse((root/'erase-consent.json').exists())
        self.assertIn('confirm',events)
        self.assertTrue(set(events).isdisjoint(('backup-old','clear-old','offline','write-gpt','format','payloads','boot')))
    def test_legacy_resize_keeps_saved_backup_policy(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:events=self._wizard(Path(d),mode='resize',legacy=True)
        self.assertNotIn('plan',events)
        self.assertLess(events.index('backup-old'),events.index('clear-old'))
        self.assertLess(events.index('clear-old'),events.index('write-gpt'))
    def test_legacy_reinstall_keeps_saved_backup_policy(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:events=self._wizard(Path(d),mode='reinstall',legacy=True)
        self.assertNotIn('plan',events);self.assertNotIn('write-gpt',events);self.assertNotIn('format-offline',events)
        self.assertLess(events.index('backup-old'),events.index('clear-old'))
        self.assertLess(events.index('clear-old'),events.index('format'))
    def test_backup_verification_failure_blocks_reinstall_and_legacy_resize(self):
        for mode in ('reinstall','resize'):
            with self.subTest(mode=mode),tempfile.TemporaryDirectory(dir=WORK) as d:
                events=self._wizard(Path(d),mode=mode,legacy=True,old_log_failure=True)
                self.assertIn('backup-old',events)
                for forbidden in ('write-gpt','format','payloads','esp','boot'):self.assertNotIn(forbidden,events)
    def test_no_backup_resume_rejects_old_backup_or_mismatched_consent(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:
            root=Path(d);plan=dict(mode='resize',total_gib=64,changes_gpt=True,format_android=True,previous_logs_must_be_backed_up=False)
            save(root/'partition-plan.json',plan)
            for step in ('old-install-backup','old-log-clear'):
                with self.assertRaisesRegex(RuntimeError,'已有旧安装'):main.backup_policy(root,'resize',plan,{step:{'status':'failed'}},'TEST')
            steps={'write-gpt':{'status':'done'}}
            with self.assertRaisesRegex(RuntimeError,'缺少原会话'):main.backup_policy(root,'resize',plan,steps,'TEST')
            consent=dict(mode='resize',device_serial_sha256=sha(b'TEST'),total_gib=64,old_installation_backup_required=False)
            save(root/'erase-consent.json',consent)
            self.assertFalse(main.backup_policy(root,'resize',plan,steps,'TEST'))
            for change in (dict(total_gib=128),dict(device_serial_sha256=sha(b'OTHER')),dict(mode='reinstall'),dict(old_installation_backup_required=True)):
                save(root/'erase-consent.json',{**consent,**change})
                with self.assertRaisesRegex(RuntimeError,'不匹配'):main.backup_policy(root,'resize',plan,steps,'TEST')
            (root/'old-install-backup').mkdir()
            with self.assertRaisesRegex(RuntimeError,'已有旧安装'):main.backup_policy(root,'resize',plan,{},'TEST')
    def test_modified_local_log_backup_not_cleared(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:
            root=Path(d);save(root/'old-install-backup/backup.json',dict(status='old-esp-and-full-log-backups-verified',
                files=[dict(file='runtime-tail.bin',sha256='expected')]))
            with patch.multiple(deploy,assert_recovery=lambda *a:None,same_gpt=lambda *a:None,saved_gpt=lambda *a:None,
                digest=lambda *a:'changed'),patch.object(deploy,'Writer') as writer:
                with self.assertRaisesRegex(RuntimeError,'备份发生变化'):deploy.clear_old_logs(object(),root)
                writer.assert_not_called()
    def test_no_backup_reinstall_resume_requires_original_consent_after_format(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:
            root=Path(d);plan=dict(mode='reinstall',total_gib=64,changes_gpt=False,format_android=False,
                                 previous_logs_must_be_backed_up=False)
            save(root/'partition-plan.json',plan)
            for status in ('running','failed','done'):
                steps={'format':{'status':status}}
                self.assertTrue(installation_started(steps))
                (root/'erase-consent.json').unlink(missing_ok=True)
                with self.assertRaisesRegex(RuntimeError,'缺少原会话'):main.backup_policy(root,'reinstall',plan,steps,'TEST')
                consent=dict(mode='reinstall',device_serial_sha256=sha(b'TEST'),total_gib=64,old_installation_backup_required=False)
                save(root/'erase-consent.json',consent)
                self.assertFalse(main.backup_policy(root,'reinstall',plan,steps,'TEST'))
                for change in (dict(total_gib=128),dict(mode='resize'),dict(device_serial_sha256=sha(b'OTHER')),
                               dict(old_installation_backup_required=True)):
                    save(root/'erase-consent.json',{**consent,**change})
                    with self.assertRaisesRegex(RuntimeError,'不匹配'):main.backup_policy(root,'reinstall',plan,steps,'TEST')
    def test_no_backup_reinstall_cannot_bypass_existing_backup_or_change_android_scope(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:
            root=Path(d);plan=dict(mode='reinstall',total_gib=64,changes_gpt=False,format_android=False,
                                 previous_logs_must_be_backed_up=False)
            save(root/'partition-plan.json',plan)
            for name in ('old-install-backup','old-log-clear'):
                with self.assertRaisesRegex(RuntimeError,'已有旧安装'):
                    main.backup_policy(root,'reinstall',plan,{name:{'status':'failed'}},'TEST')
            for key in ('changes_gpt','format_android'):
                changed={**plan,key:True};save(root/'partition-plan.json',changed)
                with self.assertRaisesRegex(RuntimeError,'范围与模式'):
                    main.backup_policy(root,'reinstall',changed,{},'TEST')
            save(root/'partition-plan.json',plan);(root/'old-install-backup').mkdir()
            with self.assertRaisesRegex(RuntimeError,'已有旧安装'):main.backup_policy(root,'reinstall',plan,{},'TEST')
    def test_reinstall_format_does_not_call_twrp_format_data(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:
            root=Path(d);old,_=split_userdata(fixture(),64);save(root/'partition-plan.json',{'format_android':False});commands=[]
            class D:
                def read(self,*a):
                    from test_recovery_checks import fat_fixture
                    return fat_fixture()
                def shell(self,cmd,**kwargs):
                    commands.append(cmd)
                    if 'for x in mkfs.fat mkfs.vfat' in cmd:return b'mkfs.fat'
                    if cmd.startswith('readlink -f '):
                        name=cmd.rsplit('/',1)[-1];e=next(e for e in old.entries if e['name']==name)
                        return f"/dev/block/sda{e['index']}".encode()
                    if cmd.startswith('blockdev --getsize64 '):
                        number=int(cmd.rsplit('sda',1)[-1]);e=next(e for e in old.entries if e['index']==number)
                        return str((e['end']-e['start']+1)*4096).encode()
                    return b''
            with patch.multiple(deploy,assert_recovery=lambda *a:None,saved_gpt=lambda *a:old,same_gpt=lambda *a:None),patch('raw_data_format.selected',return_value=True),patch('raw_data_format.run') as native:
                result=deploy.format_android_esp(D(),root)
                native.assert_not_called()
            self.assertFalse(result['android_formatted'])
            self.assertNotIn('twrp format data',commands)
            self.assertTrue(any('mkfs.fat' in x and 'sda35' in x for x in commands))

class RecoveryNumericReadTests(unittest.TestCase):
    def test_empty_hash_read_is_repeated_but_write_command_is_never_retried(self):
        commands=[]
        class D:
            def shell(self,cmd,**kw):
                commands.append(cmd)
                if cmd.startswith('mkdir'):return b''
                return b'' if len(commands)==2 else b'a'*64+b'  -\n'
        with tempfile.TemporaryDirectory(dir=WORK) as d,patch('core.time.sleep'):
            writer=deploy.Writer(D(),Path(d))
            self.assertEqual(writer.range_hash('/dev/block/sda36',0,4096),'a'*64)
        self.assertEqual(commands[1],commands[2])
        self.assertTrue(all('of=' not in cmd for cmd in commands))

    def test_empty_numeric_read_retries_without_skipping_validation(self):
        class D:
            def __init__(self):self.calls=[];self.values=iter([b'',b'123\n'])
            def shell(self,cmd,**kw):self.calls.append(cmd);return next(self.values)
        d=D()
        with patch('core.time.sleep'):
            self.assertEqual(read_number(d,'cat /sys/devices/soc0/serial_number'),123)
        self.assertEqual(d.calls,['cat /sys/devices/soc0/serial_number']*2)
    def test_repeated_empty_and_invalid_numeric_value_still_stop(self):
        class D:
            def __init__(self,value):self.value=value;self.count=0
            def shell(self,cmd,**kw):self.count+=1;return self.value
        for value,expected in ((b'',3),(b'not-a-number',1)):
            d=D(value)
            with patch('core.time.sleep'),self.assertRaises(RuntimeError):read_number(d,'blockdev --getss /dev/block/sda')
            self.assertEqual(d.count,expected)

class ResourceProgressTests(unittest.TestCase):
    def test_resumed_download_merge_receipt_and_progress_without_network(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:
            root=Path(d);memory=io.BytesIO();manifest=b'test BuildManifest'
            with zipfile.ZipFile(memory,'w',zipfile.ZIP_STORED) as z:
                z.writestr('BuildManifest.plist',manifest);z.writestr('payload',b'abcd'*100)
            data=memory.getvalue();total=len(data);middle=total//2
            cfg=dict(directory='OS',url='https://example.invalid/test.ipsw',total_bytes=total,buildmanifest_sha256=sha(manifest))
            save(root/'configs/firmware.json',cfg)
            original=root/'OS/original';chunks=original/'test.ipsw.chunks'
            save(chunks/'plan.json',dict(url=cfg['url'],total_bytes=total,prefix_bytes=4,prefix_sha256=sha(data[:4]),ranges=[[4,middle-1],[middle,total-1]]))
            (original/'test.ipsw.part').write_bytes(data[:4]);(chunks/'000000000004.part').write_bytes(data[4:20])
            def local_fetch(url,size,proxy,start,end,path):
                old=path.stat().st_size if path.exists() else 0
                with path.open('ab') as f:f.write(data[start+old:end+1])
                return path
            with patch.object(fetch_full_ipsw,'ROOT',root),patch.object(fetch_full_ipsw,'fetch_chunk',side_effect=local_fetch),\
                patch.object(sys,'argv',['fetch_full_ipsw.py','--config',str(root/'configs/firmware.json')]),contextlib.redirect_stdout(io.StringIO()):
                fetch_full_ipsw.main()
            self.assertEqual((original/'test.ipsw').read_bytes(),data)
            receipt=load(root/'OS/manifests/full-ipsw-receipt.json')
            self.assertTrue(receipt['full_zip_crc_verified']);self.assertEqual(receipt['sha256'],sha(data))
            self.assertEqual(load(root/'resource-progress.json')['phase'],'verify-zip')
    def test_apfs_hash_progress_keeps_geometry_and_hash_validation(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:
            root=Path(d);raw=bytearray(4096);raw[32:36]=b'NXSB';struct.pack_into('<IQ',raw,36,4096,1)
            image=root/'test.apfs';image.write_bytes(raw);expected=dict(bytes=len(raw),sha256=sha(raw))
            with contextlib.redirect_stdout(io.StringIO()):
                progress=resource_progress.Progress(root,'verify-20F66-OS.apfs',len(raw))
                import_system.validate_raw(image,expected,progress)
            self.assertEqual(load(root/'resource-progress.json')['done'],4096)
            raw[-1]^=1;image.write_bytes(raw)
            with self.assertRaisesRegex(ValueError,'differs from pinned'):
                import_system.validate_raw(image,expected)
    def test_resumed_bytes_are_not_counted_as_new_speed_and_idle_goes_to_zero(self):
        display=resource_progress.Display()
        first=display.line(dict(phase='downloading',done=5*GIB,total=10*GIB),now=0)
        self.assertIn('50.0%',first);self.assertIn('计算中',first)
        moving=display.line(dict(phase='downloading',done=6*GIB,total=10*GIB),now=2)
        self.assertIn('512.00 MiB/s',moving);self.assertIn('00:00:08',moving)
        idle=display.line(dict(phase='downloading',done=6*GIB,total=10*GIB),now=15)
        self.assertIn('0.00 MiB/s',idle);self.assertIn('剩余 --',idle)
    def test_phase_change_resets_speed_and_percentage(self):
        display=resource_progress.Display()
        display.line(dict(phase='downloading',done=100,total=100),now=0)
        line=display.line(dict(phase='verify-zip',done=10,total=200),now=1)
        self.assertIn('5.0%',line);self.assertIn('计算中',line);self.assertIn('校验',line)
    def test_old_download_counts_partial_ranges_and_view_does_not_write(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:
            root=Path(d);save(root/'configs/firmware.json',dict(directory='OS',url='https://example.invalid/test.ipsw',total_bytes=20))
            chunk=root/'OS/original/test.ipsw.chunks'
            save(chunk/'plan.json',dict(prefix_bytes=4,ranges=[[4,11],[12,19]]))
            (chunk/'000000000004.part').write_bytes(b'x'*8)
            (chunk/'000000000012.part').write_bytes(b'x'*2)
            before={p.relative_to(root):p.read_bytes() for p in root.rglob('*') if p.is_file()}
            report=resource_progress.snapshot(root,{'status':'downloading'})
            self.assertEqual((report['done'],report['total']),(14,20))
            after={p.relative_to(root):p.read_bytes() for p in root.rglob('*') if p.is_file()}
            self.assertEqual(before,after)
            assembled=chunk.parent/'test.ipsw.assembling';assembled.write_bytes(b'x'*20)
            report=resource_progress.snapshot(root,{'status':'downloading'})
            self.assertEqual(report['phase'],'verify-zip');self.assertIsNone(report['total'])
    def test_ready_overrides_old_phase(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:
            root=Path(d);save(root/'resource-progress.json',dict(phase='downloading',done=1,total=20))
            self.assertEqual(resource_progress.snapshot(root,{'status':'ready'})['phase'],'ready')
    def test_wait_displays_updates_without_status_change(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:
            root=Path(d);save(root/'resources.json',dict(status='downloading'))
            states=[dict(status='downloading'),dict(status='downloading'),dict(status='ready')]
            reports=[dict(phase='downloading',done=10,total=100),dict(phase='downloading',done=20,total=100),dict(phase='ready')]
            output=io.StringIO()
            with patch('main.load',side_effect=states),patch('main.snapshot',side_effect=reports),patch('main.time.sleep'),contextlib.redirect_stdout(output):
                main.wait_resources(root,None)
            for expected in ('10.0%','20.0%','100.0%'):self.assertIn(expected,output.getvalue())
    def test_progress_zip_reader_still_rejects_corrupt_crc(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:
            memory=io.BytesIO()
            with zipfile.ZipFile(memory,'w',zipfile.ZIP_STORED) as z:z.writestr('payload',b'abcdef')
            good=memory.getvalue()
            with patch.object(fetch_full_ipsw,'ROOT',Path(d)),contextlib.redirect_stdout(io.StringIO()):
                with zipfile.ZipFile(io.BytesIO(good)) as z:fetch_full_ipsw.verify_zip(z)
                report=load(Path(d)/'resource-progress.json')
                self.assertEqual((report['done'],report['total']),(6,6))
                bad=bytearray(good);bad[30+len('payload')]^=1
                with zipfile.ZipFile(io.BytesIO(bad)) as z:
                    with self.assertRaises(zipfile.BadZipFile):fetch_full_ipsw.verify_zip(z)

class RecoveryPersistTests(unittest.TestCase):
    def test_completed_recovery_entry_in_current_recovery_does_not_reboot(self):
        class D:
            def mode(self):return 'recovery'
        with tempfile.TemporaryDirectory(dir=WORK) as d:
            with patch('main.recovery_boot') as boot:
                main.reenter_if_android(Journal(d),D(),Path(d),'recovery.img')
                boot.assert_not_called()
    def test_returned_android_reentry_refuses_previous_writes(self):
        class D:
            def mode(self):return 'android'
        with tempfile.TemporaryDirectory(dir=WORK) as d:
            j=Journal(d);j.data['steps']['format']={'status':'done'}
            with self.assertRaisesRegex(RuntimeError,'已有写入记录'):
                main.reenter_if_android(j,D(),Path(d),'recovery.img')
    def test_missing_fstab_persist_is_mounted_readonly_and_unmounted(self):
        commands=[]
        class D:
            recovery=True
            def shell(self,cmd):
                raise AssertionError('read-only identity check cannot require a device action ticket')
            def query(self,cmd,**kw):
                if cmd.startswith('test -f '):return b'no'
                if cmd=='readlink -f /dev/block/by-name/persist':return b'/dev/block/sdf7\n'
                commands.append(cmd);w=b'wlan0=001122334455\n'
                self_raw=str(len(w)).encode()+b'\n'+w+b'\x00\x0a\xff\x0d\x0a\x01'
                assert ' | base64' in cmd
                return __import__('base64').encodebytes(self_raw).replace(b'\n',b'\r\n')
        base,wifi,bt=identity.persist_files(D())
        self.assertEqual((wifi,bt),(b'wlan0=001122334455\n',b'\x00\x0a\xff\x0d\x0a\x01'))
        self.assertEqual(len(commands),1);s=commands[0]
        for token in ('mount -t ext4 -o ro,noload','mktemp -d','umount "$m"','trap ','test "$ro" = 1','p=/dev/block/sdf7;'):self.assertIn(token,s)
    def test_resume_verifies_current_recovery_without_reboot_and_preserves_failure(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:
            root=Path(d);journal=Journal(root)
            previous=dict(status='failed',started=123,destructive=True,error='persist unavailable')
            journal.data['steps']['recovery-enter']=previous;journal.flush()
            save(root/'device/target/inventory.json',dict(properties={'ro.boot.slot_suffix':'_a'}))
            save(root/'device/boot-fingerprints.json',{'boot_a':'same'})
            class D:
                def wait_recovery(self):return 'test-boot-id'
                def shell(self,cmd):
                    if cmd!='getprop ro.boot.slot_suffix':raise AssertionError(cmd)
                    return b'_a'
            with patch('main.verify_recovery_environment',return_value=dict(recovery_verified=True)),\
                patch.multiple(deploy,same_gpt=lambda *a:None,saved_gpt=lambda *a:None,boot_fingerprints=lambda *a:{'boot_a':'same'}),\
                contextlib.redirect_stdout(io.StringIO()):
                result=main.resume_recovery_verification(journal,D(),root,'recovery.img')
            self.assertEqual(result['additional_boots'],0)
            self.assertEqual(journal.data['steps']['recovery-enter']['status'],'done')
            self.assertEqual(journal.data['steps']['recovery-enter']['previous_attempt'],previous)
            self.assertFalse(load(root/'recovery-resume.json')['device_writes'])
    def test_resume_does_not_reset_any_started_write(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:
            journal=Journal(d);journal.data['steps']={'recovery-enter':{'status':'failed'},'format':{'status':'failed'}}
            with self.assertRaisesRegex(RuntimeError,'设备写入阶段'):
                main.resume_recovery_verification(journal,object(),Path(d),'recovery.img')
            self.assertEqual(journal.data['steps']['recovery-enter']['status'],'failed')

class KernelIdentityContractTests(unittest.TestCase):
    def test_legacy_rejects_installation_uuid_but_generic_accepts_it(self):
        with tempfile.TemporaryDirectory(dir=WORK) as d:
            root=Path(d);kernel=root/'kernel.macho';kernel.write_bytes(b'legacy kernel')
            template=load(ROOT/'configs/nabu-storage-layout.json')
            cfg=json.loads(json.dumps(template))
            cfg['data']['container_uuid']=str(uuid.uuid4());cfg['data']['volume_uuid']=str(uuid.uuid4())
            with self.assertRaisesRegex(RuntimeError,'STO360'):
                kernel_data_uuid_policy(kernel,cfg,template)
            kernel.write_bytes(b'NABU STORAGE ABI: APFS_UUID_ANY')
            self.assertEqual(kernel_data_uuid_policy(kernel,cfg,template),'installation-specific')
    def test_all_install_modes_use_shared_kernel_identity_and_capacity_contract(self):
        for mode in ('fresh','reinstall','resize'):
            for generic in (False,True):
                for total in ((64,128) if generic else (64,)):
                    with self.subTest(mode=mode,generic=generic,total=total),tempfile.TemporaryDirectory(dir=WORK) as d:
                        root=Path(d);save(root/'configs/nabu-storage-layout.json',load(ROOT/'configs/nabu-storage-layout.json'))
                        save(root/'device/target/inventory.json',dict(ram_gib=12))
                        before=fixture(512)
                        if mode!='fresh':before,_=split_userdata(before,total if mode=='reinstall' else 256)
                        deploy.save_gpt(root,before,'before')
                        (root/'kernel.macho').write_bytes(b'NABU STORAGE ABI: APFS_UUID_ANY; NABU STORAGE ABI: NABUDYN2' if generic else b'legacy')
                        profile=dict(storage='dynamic' if generic else 'legacy64',kernel='kernel.macho')
                        plan=main.plan_layout(root,profile,total,mode)
                        cfg=load(root/'configs/selected-layout.json');template=load(root/'configs/nabu-storage-layout.json')
                        for field in ('container_uuid','volume_uuid'):
                            self.assertEqual(cfg['data'][field]!=template['data'][field],generic)
                        self.assertEqual(cfg['data']['bytes'],(total-15)*GIB)
                        self.assertEqual(plan['format_android'],mode!='reinstall')
                        self.assertIs(plan['previous_logs_must_be_backed_up'],False)
                        self.assertEqual(plan['changes_gpt'],mode!='reinstall')
                        if mode=='reinstall':
                            after=deploy.saved_gpt(root,'after')
                            self.assertEqual((before.primary,before.backup),(after.primary,after.backup))
                        if mode=='resize':self.assertEqual(plan['android_bytes_returned'],(256-total)*GIB)

class RealAssemblyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory(dir=WORK);cls.root=Path(cls.temp.name)
        r=cls.root
        for name in ('configs','tools','firmware','reference'):
            shutil.copytree(ROOT/name,r/name,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        (r/'artifacts').mkdir()
        # Hard links only for read-only shipped binaries; fixtures never modify those bytes.
        shutil.copytree(ROOT/'artifacts',r/'artifacts',dirs_exist_ok=True,copy_function=os.link)
        o=r/'target-inputs/personalized';o.mkdir(parents=True)
        (o/'wifi-mac.bin').write_bytes(bytes.fromhex('001122334455'))
        (o/'bluetooth-address-hci.bin').write_bytes(bytes.fromhex('564433221100'))
        (o/'image4-nonce-key.bin').write_bytes(bytes(range(16)))
        (o/'fairplay-local-key.bin').write_bytes(bytes(reversed(range(16))))
        (o/'compatibility-label.txt').write_text('NABUFIXTURE')
        save(o/'power-and-identity.json',dict(device='nabu',rtc_offset_seconds=1700000000,soc_identity=dict(soc_id=339,serial_number=123456)))
        shutil.copytree(r/'firmware/nabu-wireless',o/'wireless-original')
        shutil.copytree(r/'firmware/adreno640',o/'gpu')
        (o/'rmtfs').mkdir();save(o/'rmtfs/snapshot.json',dict(files=[]))
        py=str(ROOT/'host/python/python.exe')
        subprocess.run([py,'-X','utf8',str(r/'tools/prepare_nabu_bluetooth_firmware.py'),'--firmware',str(o/'wireless-original'),'--address-hci',str(o/'bluetooth-address-hci.bin'),'--rom-version',str(r/'reference/bluetooth-rom-reference.json'),'--output',str(o/'bluetooth')],check=True,stdout=subprocess.DEVNULL)
        subprocess.run([py,'-X','utf8',str(r/'tools/prepare_nabu_modem_firmware.py'),'--firmware',str(o/'wireless-original'),'--output',str(o/'modem')],check=True,stdout=subprocess.DEVNULL)
    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()
    def test_both_profiles_both_ram_assemble_real_artifacts(self):
        from nabu_storage_layout import select_layout
        profiles=load(ROOT/'configs/deployment-profiles.json');template=load(ROOT/'configs/nabu-storage-layout.json')
        rows=[]
        for name,p in profiles.items():
            cfg=template if p['storage']=='legacy64' else select_layout(template,128)
            save(self.root/'configs/selected-layout.json',cfg)
            for ram in (6,8,12):
                with self.subTest(profile=name,ram=ram):
                    (self.root/'output/chain/EFI/Nabu16/Payloads/bootstrap-install.apfs').unlink(missing_ok=True)
                    report=assemble.build(self.root,p,ram)
                    self.assertEqual(report['status'],'assembled-locally-not-deployed')
                    self.assertEqual(len(report['files']),7 if p.get('install_bootstrap') else 6);self.assertFalse(report['log_prepared'])
                    self.assertLessEqual(report['bootargs_bytes'],608)
                    self.assertTrue(load(self.root/'output/identity-check.json')['bluetooth_nvm_hci_adt_equal'])
                    rows.append(dict(profile=name,ram_gib=ram,bootargs_bytes=report['bootargs_bytes'],passed=True))
        save(WORK/'assembly-matrix.json',rows)

    def test_gpu365_all_new_data_modes_use_correct_menu_images_and_identity(self):
        import tomllib
        profiles=load(ROOT/'configs/deployment-profiles.json');p=profiles['GPU365'];expected=load(ROOT/'reference/GPU365-bootstrap.json')
        kernel=load(ROOT/'reference/GPU365-kernel.json');rows=[];seen=set();root=self.root
        reference=next(e for e in tomllib.loads((root/p['menu']).read_text())['entry'] if e.get('type')=='xnu')
        for mode,ram,total in [('fresh',6,32),('fresh',8,64),('fresh',12,256),('reinstall',6,64),('reinstall',8,64),('reinstall',12,128),('resize',6,128),('resize',8,128),('resize',12,512)]:
            with self.subTest(mode=mode,ram=ram,total=total):
                save(root/'device/target/inventory.json',dict(ram_gib=ram));before=fixture(1024)
                if mode!='fresh':before,_=split_userdata(before,total if mode=='reinstall' else 256)
                deploy.save_gpt(root,before,'before');plan=main.plan_layout(root,p,total,mode)
                cfg=load(root/'configs/selected-layout.json')['data'];ids=(cfg['container_uuid'],cfg['volume_uuid'])
                self.assertTrue(all(i not in seen for i in ids));self.assertNotEqual(*ids);seen.update(ids)
                self.assertEqual(cfg['bytes'],(total-15)*GIB);self.assertEqual(plan['format_android'],mode!='reinstall');self.assertEqual(plan['changes_gpt'],mode!='reinstall')
                save(root/'data-selected/data-image.json',dict(container_uuid=ids[0],volume_uuid=ids[1],image_bytes=cfg['bytes'],host_apfsck_passed=True))
                report=assemble.build(root,p,ram,new_data=True);self.assertEqual(report['default_entry'],'nabu365-daily')
                self.assertEqual(report['data_uuid_policy'],'installation-specific');self.assertFalse(report['log_prepared'])
                chain=root/'output/chain'; menu=tomllib.loads((chain/'EFI/UniXNU/unixnu.toml').read_text());entries={e['id']:e for e in menu['entry']}
                self.assertEqual(menu['boot']['default'],'nabu365-daily');self.assertEqual(list(entries),['nabu365-daily','nabu365-setup','reset'])
                daily=entries['nabu365-daily'];setup=entries['nabu365-setup']
                self.assertEqual(daily['initrd'],setup['initrd']);self.assertEqual(daily['path'],setup['path'])
                self.assertEqual(daily['args'].split(),[w for w in setup['args'].split() if w not in ('nabu-log-slot=1','nabu-log-span=8')])
                hashes={f['path']:f['sha256'] for f in report['files']}
                self.assertEqual(setup['args'],reference['args'])
                self.assertEqual(hashes['EFI/Nabu16/Payloads/bootstrap.apfs'],expected['reference_sha256'])
                for entry,key in [('nabu365-daily','install_sha256'),('nabu365-setup','install_sha256')]:
                    e=entries[entry];self.assertIn('vm_compression_limit=262144',e['args'].split())
                    self.assertEqual(hashes[e['path'].lstrip('\\').replace('\\','/')],kernel['kernel_sha256']);self.assertEqual(hashes[e['initrd'].lstrip('\\').replace('\\','/')],expected[key])
                self.assertEqual(digest(root/'output/boot-GPU365.img'),digest(ROOT/p['boot']))
                checks=load(root/'output/identity-check.json');self.assertTrue(checks['bluetooth_nvm_hci_adt_equal'] and checks['wifi_adt_equal'])
                from board_ram import adt
                _,kids=adt.parse((chain/'EFI/Nabu16/Payloads/kernel.macho.adt').read_bytes());chosen=next(v for v,_ in kids if v['name']==b'chosen\0');self.assertEqual(struct.unpack('<Q',chosen['darwinboot-memory-size'])[0],ram<<30)
                self.assertEqual(checks['ram_gib'],ram);rows.append(dict(mode=mode,ram_gib=ram,total_gib=total,independent_data_uuids=True,selected_initialization=True,reference_image_intact=True,three_entry_boot_menu=True,bluetooth_identity_checked=True))
        save(WORK/'gpu365-new-data-matrix.json',rows)
        wrong=load(root/'data-selected/data-image.json');wrong['volume_uuid']=str(uuid.uuid4());save(root/'data-selected/data-image.json',wrong)
        with self.assertRaisesRegex(RuntimeError,'新 Data 收据'):assemble.build(root,p,12,new_data=True)

    def test_gpu365_actual_formatter_produces_accepted_uuid_pair(self):
        import os
        if os.name!='nt':self.skipTest('Windows portable formatter')
        root=self.root;p=load(ROOT/'configs/deployment-profiles.json')['GPU365']
        save(root/'device/target/inventory.json',dict(ram_gib=6));deploy.save_gpt(root,fixture(128),'before');main.plan_layout(root,p,32,'fresh')
        layout=root/'configs/selected-layout.json';cfg=load(layout)['data']
        with tempfile.TemporaryDirectory(dir=WORK) as d:
            tmp=Path(d);out=tmp/'extents';im=tmp/'data.apfs'
            subprocess.run([str(ROOT/'host/python/python.exe'),'-X','utf8',str(root/'tools/prepare_selected_data.py'),'--layout',str(layout),'--tools',str(ROOT/'host/apfs'),'--image',str(im),'--output',str(out)],check=True,stdout=subprocess.DEVNULL)
            receipt=load(out/'data-image.json');self.assertTrue(receipt['host_apfsck_passed']);self.assertEqual(receipt['image_bytes'],17*GIB)
            self.assertEqual(receipt['container_uuid'],cfg['container_uuid']);self.assertEqual(receipt['volume_uuid'],cfg['volume_uuid'])
            with im.open('rb') as f:
                self.assertEqual(uuid.UUID(bytes=f.read(4096)[72:88]),uuid.UUID(cfg['container_uuid']))
            vols=set()
            for ext in receipt['extents']:
                b=(out/ext['filename']).read_bytes();self.assertEqual(hashlib.sha256(b).hexdigest(),ext['sha256'])
                for at in range(0,len(b),4096):
                    if b[at+32:at+36]==b'APSB':vols.add(str(uuid.UUID(bytes=b[at+240:at+256])))
            self.assertEqual(vols,{cfg['volume_uuid']});save(root/'data-selected/data-image.json',receipt)
            self.assertEqual(assemble.build(root,p,6,new_data=True)['default_entry'],'nabu365-daily')


sys.path.insert(0,str(ROOT/'tests'))
from test_board_inputs import BoardInputTests
from test_preflight import PreflightTests
from test_recovery_checks import RecoveryCheckTests
from test_usb_link import USBLinkTests
from test_daily_menu import DailyMenuTests
from test_daily_gpu_update import DailyGpuUpdateTests
from test_android_radios import AndroidRadioTests
from test_format_busy import FormatBusyTests
from test_esp_preflight import EspPreflightTests
from test_raw_format import RawFormatTests
from test_payload_resume import PayloadResumeTests
from test_adb_socket import AdbSocketTests

if __name__=='__main__':
    suite=unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    save(ROOT/'validation.json',dict(passed=result.wasSuccessful(),tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),
        device_operations=False,destructive_install_device_tested=False,
        new_data_matrix=load(WORK/'gpu365-new-data-matrix.json') if (WORK/'gpu365-new-data-matrix.json').exists() else [],
        assembly_matrix=load(WORK/'assembly-matrix.json') if (WORK/'assembly-matrix.json').exists() else []))
    sys.exit(0 if result.wasSuccessful() else 1)
