"""Host-only checks for the qualified V-4 native formatting path."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
import tempfile,unittest,struct,copy,contextlib,json
import raw_data_format as r
import format_busy as resume
from core import save,load,sha,Journal

class RawFormatTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        save(self.root/'recovery-selection.json',dict(sha256=r.IMAGE))
        self.g=SimpleNamespace(sector=4096,entries=[dict(name='userdata',index=31,start=800000,end=800000+(32<<30)//4096-1),
             dict(name='metadata',index=19,start=20480,end=24575)])
        self.spec=r.targets(self.g);self.d=Mock(recovery=True);self.d.pin=('test','00000000-0000-4321-aaaa-000000000001')
        self.header=bytearray(8192);self.header[1024:1028]=self.header[5120:5124]=bytes.fromhex('1020f5f2')
        self.meta=bytearray(4096);self.meta[1080:1082]=b'\x53\xef';struct.pack_into('<I',self.meta,1048,2)
        self.reads=0
        def read(path,at,n):
            if path.endswith('sda19'):return bytes(self.meta)
            self.reads+=1;return bytes(8192) if self.reads==1 else bytes(self.header)
        self.d.read.side_effect=read
    def test_only_qualified_image_and_safe_actual_geometry(self):
        self.assertTrue(r.selected(self.root))
        save(self.root/'recovery-selection.json',dict(sha256='foreign'));self.assertFalse(r.selected(self.root))
        for index,size in ((35,4096),(19,8192)):
            self.g.entries[1].update(index=index,end=20480+size-1)
            with self.assertRaises(RuntimeError):r.targets(self.g)
    def test_success_formats_real_nodes_once_and_avoids_twrp_data_cache(self):
        def shell(cmd,**kw):
            return b'FILESYSTEM_OK' if 'mount -t ' in cmd else b'success'
        self.d.shell.side_effect=shell
        with patch.object(r,'preflight',return_value=self.spec),patch.object(r,'snapshot_idle'),patch.object(r.recovery_usb,'recheck'),patch.object(r,'query',return_value=b'UNMOUNTED'):
            got=r.run(self.d,self.root,self.g,'format-data.log')
        self.assertEqual(got['userdata_header_sha256'],sha(self.header));self.assertEqual(self.d.shell.call_count,6)
        cmds=[v.args[0] for v in self.d.shell.call_args_list]
        self.assertIn('/system/bin/make_f2fs -g android -O project_quota,extra_attr /dev/block/sda31 8388604',cmds[0])
        self.assertIn('sload_f2fs -t /data /dev/block/sda31',cmds[1]);self.assertIn('mke2fs -t ext4',cmds[2])
        for v in cmds:self.assertNotIn('twrp format',v);self.assertNotIn('/dev/block/dm-',v)
        self.assertIn('e2fsdroid -e -S /file_contexts -a /metadata',cmds[3])
        self.assertIn('mount -t f2fs -o ro,norecovery',cmds[4]);self.assertIn('mount -t ext4 -o ro,noload',cmds[5])
        self.assertEqual(load(self.root/'raw-format-progress.json')['status'],'formatted-and-readback-verified')
    def test_partial_format_is_not_replayed(self):
        self.d.shell.side_effect=RuntimeError('reply unknown')
        with patch.object(r,'preflight',return_value=self.spec),patch.object(r,'snapshot_idle'),patch.object(r.recovery_usb,'recheck'):
            with self.assertRaisesRegex(RuntimeError,'unknown'):r.run(self.d,self.root,self.g,'format-data.log')
            with self.assertRaisesRegex(RuntimeError,'禁止自动重试'):r.run(self.d,self.root,self.g,'format-data.log')
        self.assertEqual(self.d.shell.call_count,1);self.assertEqual(load(self.root/'raw-format-progress.json')['steps']['userdata-f2fs']['status'],'unconfirmed')
    def test_readback_cannot_accept_old_or_incomplete_filesystems(self):
        for a,b,prior in ((self.header,self.meta,sha(self.header)),(bytes(8192),self.meta,'x'),(self.header,bytes(4096),'x')):
            with self.assertRaises(RuntimeError):r.check_headers(a,b,prior)
    def test_metadata_other_mount_is_not_unmounted(self):
        bad=b'8 1 259:3 / /other rw - ext4 /dev/block/sda19 rw\nEND\n'
        with patch.object(r,'query',return_value=bad),self.assertRaises(RuntimeError):r.prepare_metadata(self.d,self.root,self.g)
        self.d.shell.assert_not_called()
    def test_metadata_unmount_has_separate_no_replay_receipt(self):
        raw=b'8 1 259:3 / /metadata rw - ext4 /dev/block/sda19 rw\nEND\n'
        with patch.object(r,'query',side_effect=[raw,b'READY']):r.prepare_metadata(self.d,self.root,self.g)
        self.assertEqual(self.d.shell.call_count,1)
        with patch.object(r,'query',return_value=raw),self.assertRaisesRegex(RuntimeError,'不会重发'):r.prepare_metadata(self.d,self.root,self.g)
        self.assertEqual(self.d.shell.call_count,1)
    def test_stale_cache_refusal_requires_exact_preformatter_trace(self):
        marker="I:Command 'format data' received"
        tail=['I:checking for merges','I:Block device not present, cannot format Data.','Unable to wipe Data.','Done processing script file',
              'I:Done reading ORS command from command line','I:operation_end - status=0',"I:Set page: 'main2'"]
        text='\n'.join(['Primary_Block_Device: /dev/block/sda31','Decrypted_Block_Device: /dev/block/dm-6',marker,
                        "I:command is: 'format'","I:value is: 'data'",'I:Checking partition: /data',*tail]).encode()
        local=b'Unable to wipe Data.\nDone processing script file\n'
        self.assertTrue(resume.confirm_missing_output(text,local,'sda31'))
        for data in (text+b'\nnew action',text.replace(b"I:command is: 'format'",b'make_f2fs finished'),text+text):
            with self.assertRaises(RuntimeError):resume.confirm_missing_output(data,local,'sda31')

    def test_unqualified_tools_stop_before_any_shell_mutation(self):
        with patch.object(r,'query',side_effect=RuntimeError('hash mismatch')):
            with self.assertRaisesRegex(RuntimeError,'hash mismatch'):r.run(self.d,self.root,self.g,'format-data.log')
        self.d.shell.assert_not_called();self.assertFalse((self.root/'raw-format-progress.json').exists())

    def test_seed_failure_stops_before_metadata_format(self):
        self.d.shell.side_effect=[b'created',RuntimeError('seed failed')]
        with patch.object(r,'preflight',return_value=self.spec),patch.object(r,'snapshot_idle'),patch.object(r.recovery_usb,'recheck'):
            with self.assertRaisesRegex(RuntimeError,'seed failed'):r.run(self.d,self.root,self.g,'format-data.log')
        self.assertEqual(self.d.shell.call_count,2)
        steps=load(self.root/'raw-format-progress.json')['steps']
        self.assertEqual(steps['userdata-f2fs']['status'],'done');self.assertEqual(steps['userdata-seed']['status'],'unconfirmed')
        self.assertNotIn('metadata-ext4',steps)

    def test_active_or_unknown_snapshot_blocks_wiping(self):
        raw=bytearray(4096);raw[0]=2;struct.pack_into('<I',raw,1,0x56740ab0)
        r.merge_idle(raw)
        for status in (1,2,3,4,255):
            raw[5]=status
            with self.assertRaisesRegex(RuntimeError,'OTA'):r.merge_idle(raw)
        for other in (bytes(4096),raw[:64],b'wrong'):
            with self.assertRaises(RuntimeError):r.merge_idle(other)

    def test_pending_snapshot_prevents_progress_and_formatters(self):
        with patch.object(r,'preflight',return_value=self.spec),patch.object(r.recovery_usb,'recheck'),patch.object(r,'snapshot_idle',side_effect=RuntimeError('OTA active')):
            with self.assertRaisesRegex(RuntimeError,'OTA active'):r.run(self.d,self.root,self.g,'format-data.log')
        self.d.shell.assert_not_called();self.assertFalse((self.root/'raw-format-progress.json').exists())

    def repair_fixture(self):
        j=Journal(self.root);j.data['steps']={'format':dict(status='failed',error=resume.ERROR),
            'write-gpt':dict(status='done',result={'status':'both-copies-readback-verified'})};j.flush()
        save(self.root/'recovery-selection.json',dict(sha256=r.IMAGE,path='test.img'))
        save(self.root/'device/target/inventory.json',dict(properties={'ro.boot.slot_suffix':'_a'}))
        save(self.root/'device/boot-fingerprints.json',{'boot':'same'})
        self.d.fb.return_value='OK';self.d.previous_boot='android-boot';self.d.wait_recovery.return_value=self.d.pin[-1]
        st=contextlib.ExitStack();self.addCleanup(st.close)
        for obj,name,value in ((resume,'saved_refusal',{}),(resume.deploy,'saved_gpt',self.g),
                               (resume.deploy,'same_gpt',None),(resume.deploy,'boot_fingerprints',{'boot':'same'}),(resume,'digest',r.IMAGE)):
            st.enter_context(patch.object(obj,name,return_value=value))
        import main
        st.enter_context(patch.object(main,'verify_recovery_environment',return_value={'recovery_verified':True,'boot_id':self.d.pin[-1]}))
        return j

    def test_android_resume_decline_does_not_transition(self):
        j=self.repair_fixture();before=copy.deepcopy(j.data)
        with self.assertRaisesRegex(RuntimeError,'未确认'):resume.enter_for_repair(self.root,j,self.d,lambda _:'')
        self.d.adb_call.assert_not_called();self.d.fb.assert_not_called();self.assertEqual(j.data,before)

    def test_android_resume_missing_evidence_never_reboots(self):
        j=Journal(self.root)
        with self.assertRaisesRegex(RuntimeError,'证据'):resume.enter_for_repair(self.root,j,self.d,lambda _:'yes')
        self.d.adb_call.assert_not_called();self.d.fb.assert_not_called()

    def test_one_new_recovery_preserves_original_steps_and_refuses_replay(self):
        j=self.repair_fixture();before=copy.deepcopy(j.data['steps'])
        resume.enter_for_repair(self.root,j,self.d,lambda _:' YES ')
        self.d.adb_call.assert_called_once_with('reboot','bootloader',timeout=30);self.assertEqual(self.d.fb.call_count,1)
        for name,row in before.items():self.assertEqual(j.data['steps'][name],row)
        self.assertEqual(resume.repair_boot_note(self.root,j)['boot_id'],self.d.pin[-1])
        with self.assertRaisesRegex(RuntimeError,'不重复'):resume.enter_for_repair(self.root,j,self.d,lambda _:'yes')
        self.assertEqual(self.d.fb.call_count,1)

    def test_unknown_recovery_result_cannot_be_retried(self):
        j=self.repair_fixture();self.d.fb.side_effect=RuntimeError('unknown boot outcome')
        with self.assertRaisesRegex(RuntimeError,'unknown'):resume.enter_for_repair(self.root,j,self.d,lambda _:'yes')
        with self.assertRaisesRegex(RuntimeError,'不重复'):resume.enter_for_repair(self.root,j,self.d,lambda _:'yes')
        self.assertEqual(self.d.fb.call_count,1);self.assertEqual(j.data['steps'][resume.REPAIR_BOOT]['status'],'failed')

    def test_repair_offline_receipt_does_not_replace_original(self):
        from test_preflight import Fake
        d=Fake();save(self.root/'device/target/inventory.json',dict(hardware_serial='hw1',properties={'ro.boot.slot_suffix':'_a'},soc_identity={'serial_number':12345}))
        old=self.root/'userdata-format-offline.json';old.write_bytes(b'original receipt')
        save(self.root/'recovery-usb/format-repair-enter',dict(phase='verified',boot_id=d.id))
        with patch.object(r.recovery_usb,'with_helper',lambda *a:contextlib.nullcontext('/tmp/mock')):
            r.recovery_usb.prepare(d,self.root,self.g,stage='format');r.recovery_usb.recheck(d,self.root,self.g,stage='format')
        self.assertEqual(old.read_bytes(),b'original receipt')
        self.assertEqual(load(self.root/'userdata-format-repair-offline.json')['boot_id'],d.id)

    def test_later_write_blocks_android_transition(self):
        j=self.repair_fixture();j.data['steps']['payload-write']={'status':'running'}
        with self.assertRaisesRegex(RuntimeError,'不能重复'):resume.enter_for_repair(self.root,j,self.d,lambda _:'yes')
        self.d.adb_call.assert_not_called()

    def test_ota_failure_records_prewrite_stage_and_no_formatter_progress(self):
        with patch.object(r,'preflight',return_value=self.spec),patch.object(r.recovery_usb,'recheck'),patch.object(r,'snapshot_idle',side_effect=RuntimeError('NABU_FS_CHECK_FAILED: metadata:content-check rc=1')):
            with self.assertRaisesRegex(RuntimeError,r'\[ota-snapshot\].*尚未发送'):r.run(self.d,self.root,self.g,'format-data.log')
        row=load(self.root/'format-precheck.json')
        self.assertEqual((row['stage'],row['status'],row['formatter_commands_sent']),('ota-snapshot','failed',0))
        self.assertFalse((self.root/'raw-format-progress.json').exists());self.d.shell.assert_not_called()

    def test_r17_precheck_evidence_rejects_changed_failure_code_or_prior_write(self):
        row={'status':'failed','destructive':True,'error':'Recovery 命令退出码 1'}
        with self.assertRaisesRegex(RuntimeError,'证据'):resume.precheck_evidence(self.root,row)
        record=dict(kind='r17-ota-precheck',failure_sha256=sha(json.dumps(row,sort_keys=True).encode()),
                    implementation_sha256=resume.R17_RAW_SHA,formatter_commands_sent=0,cause='nonempty-allow-forward-merge')
        save(self.root/'format-precheck-refusal.json',record);self.assertEqual(resume.precheck_evidence(self.root,row),record)
        for key,value in (('failure_sha256','other'),('implementation_sha256','other'),('formatter_commands_sent',1),('cause','unknown')):
            save(self.root/'format-precheck-refusal.json',dict(record,**{key:value}))
            with self.assertRaisesRegex(RuntimeError,'不匹配'):resume.precheck_evidence(self.root,row)

    def test_r17_precheck_review_does_not_require_an_unsent_format_log(self):
        j=Journal(self.root);j.data['steps']['format']={'status':'failed','error':'Recovery 命令退出码 1'}
        bound=dict(refusal_kind='r17-ota-precheck',boot_id=self.d.pin[-1],userdata='sda31')
        rec=dict(userdata_header_sha256=sha(bytes(8192)),metadata_sha256=sha(bytes(self.meta)))
        save(self.root/'format-precheck-refusal.json',rec);save(self.root/'device/boot-fingerprints.json',{})
        with patch.object(resume,'binding',return_value=bound),patch.object(resume,'repair_boot_note',return_value=None),\
             patch.multiple(resume.deploy,assert_recovery=lambda *a:None,same_gpt=lambda *a:None,saved_gpt=lambda *a:self.g,boot_fingerprints=lambda *a:{}),\
             patch.object(resume.recovery_checks,'format_ready'),patch.object(resume,'precheck_evidence',return_value=rec),\
             patch.object(r,'preflight',return_value=self.spec),patch.object(r.recovery_usb,'recheck'),patch.object(r,'snapshot_idle') as check:
            b,proof=resume.review(self.root,j,self.d)
        self.assertEqual(b,bound);self.assertTrue(proof);check.assert_called_once()
        self.assertFalse((self.root/'format-data.log').exists());self.d.adb_call.assert_not_called();self.d.fb.assert_not_called()

