"""Offline coverage for the strict busy-format recovery path; no real devices."""
import tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch,Mock
import format_busy as repair, recovery_usb as usb, deploy
from core import Journal,save,sha
from test_preflight import Fake

class FormatBusyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.d=Fake();self.j=Journal(self.root)
        self.gpt=SimpleNamespace(entries=[dict(name='userdata',index=31)])
        save(self.root/'device/target/inventory.json',dict(hardware_serial='hw1',properties={'ro.boot.slot_suffix':'_a'},soc_identity={'serial_number':12345}))
        self.cmd='/system/bin/make_f2fs -g android -O project_quota,extra_attr /dev/block/sda31 1000 && sload_f2fs -t /data /dev/block/sda31'
        tail=[self.cmd+' process ended with ERROR: 255','Unable to wipe Data.','Unable to format to remove encryption.']
        self.local=('\n'.join([*tail,'Done processing script file'])+'\n').encode()
        self.live=('\n'.join(["I:Command 'format data' received",'I:make_f2fs command: '+self.cmd,
             'F2FS-tools: mkfs.f2fs Ver: 1.14.0 (2020-08-24)','Info: Disable heap-based policy','Info: Debug level = 1','Info: Trim is enabled','Info: Set conf for android','Info: Enable Project quota',
             'Error: In use by the system!',*tail,"I:Can't probe device /dev/block/sda31","I:Unable to mount '/data'","I:Actual block device: '/dev/block/sda31', current file system: 'f2fs'",'Done processing script file','I:Done reading ORS command from command line','I:operation_end - status=0',"I:Set page: 'main2'"])+'\n').encode()
    def test_recreated_idle_mapping_is_released_only_in_refreshed_boot(self):
        import contextlib
        with patch.object(usb,'with_helper',lambda *a:contextlib.nullcontext('/tmp/mock')):
            usb.prepare(self.d,self.root,self.gpt)
            before=(self.root/'userdata-offline.json').read_bytes();self.d.id='00000000-0000-4321-aaaa-000000000002'
            save(self.root/'recovery-usb/recovery-refresh',dict(phase='verified',boot_id=self.d.id))
            self.d.mapping=True;self.d.off=True
            usb.prepare(self.d,self.root,self.gpt,stage='format');usb.recheck(self.d,self.root,self.gpt,stage='format')
            self.assertEqual(self.d.removals,1);self.assertEqual((self.root/'userdata-offline.json').read_bytes(),before)
            self.d.id='00000000-0000-4321-aaaa-000000000003'
            with self.assertRaisesRegex(RuntimeError,'已变化'):usb.recheck(self.d,self.root,self.gpt,stage='format')
            with self.assertRaisesRegex(RuntimeError,'刷新启动'):usb.prepare(self.d,self.root,self.gpt,stage='format')
    def test_busy_trace_requires_unique_same_target_and_no_intervening_actions(self):
        self.assertTrue(repair.confirm_busy_output(self.live,self.local,'sda31'))
        for raw,host,name in [(self.live+self.live,self.local,'sda31'),(self.live,self.local,'sda34'),
             (self.live+b'I:Starting wipe\n',self.local,'sda31'),(self.live.replace(b'In use by the system!',b'I/O error'),self.local,'sda31'),
             (self.live.replace(b'Info: Enable Project quota',b'Info: Wrote superblock'),self.local,'sda31'),(self.live,self.local[:-29],'sda31')]:
            with self.assertRaises(RuntimeError):repair.confirm_busy_output(raw,host,name)
    def test_unchanged_or_incomplete_f2fs_readback_is_rejected(self):
        head=bytearray(8192);head[1024:1028]=head[5120:5124]=bytes.fromhex('1020f5f2')
        prev=sha(bytes(8192));self.assertEqual(deploy.changed_f2fs_header(head,prev),sha(head))
        for value,prior in ((head,sha(head)),(head[:4096],prev),(head[:5120]+bytes(3072),prev)):
            with self.assertRaises(RuntimeError):deploy.changed_f2fs_header(value,prior)
    def test_cancel_or_evidence_change_never_prepares_or_formats(self):
        b=dict(userdata='sda31',total_gib=64)
        for answer,reviews in [('',[(b,'proof')]),('yes',[(b,'proof'),(b,'changed')])]:
            with patch.object(repair,'review',side_effect=reviews),patch.object(deploy,'prepare_android_format') as prepare,patch.object(deploy,'format_android_esp') as fmt:
                with self.assertRaises(RuntimeError):repair.run(self.root,self.j,self.d,lambda _:answer)
                prepare.assert_not_called();fmt.assert_not_called()
    def test_completed_repair_preserves_old_failure_and_is_never_replayed(self):
        b=dict(userdata='sda31',total_gib=64);original={'status':'failed','destructive':True,'error':repair.ERROR}
        self.j.data['steps']['format']=original.copy()
        self.d.read=Mock(return_value=bytes(8192))
        def write(*args,previous_f2fs_header=None):
            self.assertEqual(previous_f2fs_header,sha(bytes(8192)))
            (self.root/'format-after-busy.log').write_bytes(b'OK')
            return dict(status='android-data-and-esp-formatted',android_formatted=True,android_filesystem='f2fs',new_header_sha256=sha(b'new'))
        with patch.object(repair,'review',return_value=(b,'proof')),patch.object(deploy,'saved_gpt',return_value=self.gpt),patch.object(deploy,'prepare_rebuild_esp'),patch.object(deploy,'prepare_android_format'),patch.object(repair,'binding',return_value=b),patch.object(deploy,'format_android_esp',side_effect=write) as fmt:
            repair.run(self.root,self.j,self.d,lambda _:' YES ')
            self.assertEqual(fmt.call_count,1);self.assertTrue(repair.recovered_format(self.root,self.j))
            (self.root/'format-after-busy.log').write_bytes(b'changed')
            with self.assertRaisesRegex(RuntimeError,'收据'):repair.recovered_format(self.root,self.j)
        self.assertEqual(self.j.data['steps']['format'],original)
        with self.assertRaisesRegex(RuntimeError,'不能重复'):repair.review(self.root,self.j,self.d)
    def test_failed_or_unknown_repair_never_retries_or_reaches_payload(self):
        self.j.data['steps']['format']={'status':'failed','error':repair.ERROR}
        for status in ('running','failed'):
            self.j.data['steps'][repair.STEP]={'status':status}
            with self.assertRaisesRegex(RuntimeError,'不能重复'):repair.review(self.root,self.j,self.d)
            with self.assertRaisesRegex(RuntimeError,'不能自动重试'):repair.recovered_format(self.root,self.j)

