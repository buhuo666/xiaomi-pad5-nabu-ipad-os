"""Offline failure injection. No real device or destructive calls."""
import contextlib,re,struct,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from core import RecoveryReplyLost,save,load
import recovery_checks as rc
import recovery_usb as u
def fat_fixture():
    b=bytearray(4096);b[510:512]=b'\x55\xaa';b[82:90]=b'FAT32   ';b[71:82]=b'NABU_ESP   ';b[13]=8;struct.pack_into('<H',b,11,4096);struct.pack_into('<I',b,32,(4<<30)//4096);return bytes(b)
class RecoveryCheckTests(unittest.TestCase):
    def test_ram_8_boundary_ignores_swap_and_legacy_saved_inventories(self):
        from board_ram import memory
        for kib,ram in ((5*1048576,6),(6*1048576,6),(int(7.4*1048576),8),(8*1048576,8),(10*1048576,12)):
            self.assertEqual(memory.classify_meminfo(f'MemTotal: {kib} kB\nSwapTotal: 8388608 kB')[0],ram)
        for kib in (8*1048576+1,3*1048576,13*1048576):
            with self.assertRaises(ValueError):memory.classify_meminfo(f'MemTotal: {kib} kB')
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);save(root/'device/target/inventory.json',dict(ram_gib=8,android_memtotal_bytes=7<<30,device_serial_sha256='unit'))
            self.assertEqual(memory.resolve_profile(root)['primary_window_bytes'],8<<30)
            with self.assertRaises(ValueError):memory.resolve_profile(root,explicit=12)
    def test_node_refresh_waits_only_for_missing_nodes_and_rejects_wrong_link(self):
        rows=[dict(name=k,index=i,start=s,end=s+9) for k,i,s in [('userdata',31,20),('nabu_esp',35,30),('nabu_system',36,40)]]
        correct=[f"{r['name']} /dev/block/sda{r['index']} 40960 {r['start']*8}" for r in rows]
        class S:
            boot='mock';calls=0
            def read(self,cmd):
                assert 'blockdev --getsize64' in cmd and 'mkfs' not in cmd and 'format data' not in cmd;self.calls+=1
                return correct[:2]+['nabu_system pending'] if self.calls==1 else correct
        s=S()
        with patch('recovery_usb.Session',return_value=s),patch('time.sleep'):
            rc.format_ready(object(),Path('.'),SimpleNamespace(entries=rows));self.assertEqual(s.calls,2)
            correct[0]=correct[0].replace('sda31','sda32')
            with self.assertRaisesRegex(RuntimeError,'链接与计划'):rc.format_ready(object(),Path('.'),SimpleNamespace(entries=rows))
    def test_binary_payload_and_trailer_never_hide_remote_failure(self):
        data=bytes(range(256))*4+b'\x00\xff\n';tag=b'\nNABU_RC_f0:'
        self.assertEqual(rc.shell_result(data+tag+b'0\n','NABU_RC_f0'),data)
        with self.assertRaisesRegex(RuntimeError,'127.*not found'):rc.shell_result(b'dmsetup: not found'+tag+b'127\n','NABU_RC_f0')
        for broken in (b'',data+tag+b'0',data+tag+b'bad\n'):
            with self.assertRaises(RecoveryReplyLost):rc.shell_result(broken,'NABU_RC_f0')
    def test_fat32_and_data_mount_readback(self):
        rc.fat32_readback(fat_fixture(),4<<30)
        for pos in (11,13,32,71,82,510):
            b=bytearray(fat_fixture());b[pos]^=0x83
            # total sector count is allowed small alignment padding; force out-of-range for that case.
            if pos==32:struct.pack_into('<I',b,32,5)
            with self.assertRaises(RuntimeError):rc.fat32_readback(b,4<<30)
        class Mount:
            slave=b'sda31';node=b'/sys/devices/virtual/block/dm-6'
            def shell(self,c):
                if c=='cat /proc/self/mountinfo':return b'32 21 252:6 / /data rw - f2fs /dev/block/dm-6 rw\n'
                return self.node if c.startswith('readlink') else self.slave
        d=Mount();self.assertEqual(rc.data_mount(d,'sda31'),'f2fs');d.slave=b'sda30'
        with self.assertRaisesRegex(RuntimeError,'不是规划'):rc.data_mount(d,'sda31')
    def test_android13_direct_f2fs_uses_mountinfo_and_actual_userdata(self):
        class Mount:
            def shell(self,c):
                if c=='cat /proc/self/mountinfo':return b'84 16 8:34 / /data rw - f2fs /dev/block/sda34 rw\n'
                if c=='readlink -f /sys/dev/block/8:34':return b'/sys/devices/block/sda/sda34\n'
                raise AssertionError(c)
        self.assertEqual(rc.data_mount(Mount(),'sda34'),'f2fs')
        with self.assertRaisesRegex(RuntimeError,'不是规划'):rc.data_mount(Mount(),'sda31')
    def test_explicit_format_failure_and_wrong_esp_are_not_success(self):
        with self.assertRaisesRegex(RuntimeError,'格式化失败'):rc.format_output(b'format failed\nDone.\n')
        rc.format_output(b'Formatting Data using mkfs.f2fs...\nDone.\n')
        class Mount:
            def shell(self,c):
                return b'8:35' if '/sys/class/block' in c else b'11 10 0:18 / /tmp/nabu-esp rw - tmpfs tmpfs rw\n'
        with self.assertRaisesRegex(RuntimeError,'ESP 未挂载'):rc.esp_mount(Mount(),'/tmp/nabu-esp')
    def test_r3_missing_dmsetup_can_resume_but_busy_mapping_never_removed(self):
        from test_preflight import Fake
        old=SimpleNamespace(entries=[{'name':'userdata','index':31}])
        class Device(Fake):
            opens=0;native=False
            def shell(self,cmd,timeout):
                if 'command -v dmsetup || true' in cmd:return (('/system/bin/dmsetup\n' if self.native else '')+u.END+'\n').encode()
                if ' inspect ' in cmd:return f'NABU_DM_STATUS open={self.opens}\n{u.END}\n'.encode()
                return super().shell(cmd,timeout)
        for busy,native,r4,ok in [(0,False,False,True),(2,False,False,False),(0,True,False,False),(0,False,True,False)]:
            with self.subTest(busy=busy,native=native,r4=r4),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);d=Device();d.mapping=True;d.off=True;d.opens=busy;d.native=native
                save(root/'device/target/inventory.json',dict(hardware_serial='hw1',soc_identity={'serial_number':12345},properties={'ro.boot.slot_suffix':'_a'}))
                prior=dict(stage='remove-idle-mapping-about-to-send',boot_id=d.id,userdata='sda31')
                if r4:prior.update(implementation='r4',mapping='dm-4')
                save(root/'userdata-offline.json',prior)
                with patch('recovery_usb.with_helper',side_effect=lambda *_:contextlib.nullcontext('/tmp/verified-helper')):
                    if ok:u.prepare(d,root,old)
                    else:
                        with self.assertRaises(RuntimeError):u.prepare(d,root,old)
                self.assertEqual(d.removals,int(ok));self.assertEqual(d.unmounts,0)
    def test_corrupt_or_missing_previous_backup_never_reissued(self):
        from core import sha,GIB
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);plan={'mode':'resize','total_gib':64};bind=sha(b'TEST');save(root/'erase-consent.json',dict(plan,device_serial_sha256=bind))
            r=dict(status='old-esp-and-full-log-backups-verified',device_serial_sha256=bind,files=[dict(file='esp.img',bytes=4*GIB,sha256='0'*64),dict(file='runtime-tail.bin',bytes=GIB,sha256='0'*64)]);c=dict(status='cleared-and-readback-verified',slot_state='FREE',bytes=GIB)
            save(root/'old-install-backup/backup.json',r);save(root/'old-install-backup/clearing.json',c)
            j=SimpleNamespace(data={'serial':'TEST','steps':{n:{'status':'done','result':v} for n,v in [('old-install-backup',r),('old-log-clear',c)]}})
            with self.assertRaisesRegex(RuntimeError,'备份缺失'):rc.verify_saved_backup(root,j,plan)
