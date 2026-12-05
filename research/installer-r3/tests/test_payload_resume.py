"""No real USB: prefix continuation and every installation mode retain prior receipts."""
from pathlib import Path
from unittest.mock import Mock,patch
import tempfile,unittest,json,copy
import payload_resume as p,deploy
from core import save,load,Journal,sha,digest,MIB

class PayloadResumeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.boot='00000000-0000-4321-aaaa-000000000001';self.d=Mock();self.d.pin=('test',self.boot)
        self.j=Journal(self.root);self.j.data.update(profile_name='GPU365',serial='test',install_mode='resize')
        self.message='* daemon not running; starting now at tcp:5037\ncould not read ok from ADB Server\n* failed to start daemon\nerror: cannot connect to daemon'
        for path,data in [('gpt/after/primary.bin',b'primary'),('gpt/after/backup.bin',b'backup')]:
            q=self.root/path;q.parent.mkdir(parents=True,exist_ok=True);q.write_bytes(data)
        self.source=self.root/'system/20F66-OS.apfs';self.source.parent.mkdir()
        self.source.write_bytes(b'A'*(16*MIB)+b'B'*(16*MIB))
        self.item=dict(filename=self.source.name,offset=MIB,bytes=32*MIB,sha256=digest(self.source))
        save(self.root/'configs/selected-layout.json',dict(system_windows=[self.item]))
        self.fixture_mode('resize')
    def fixture_mode(self,mode):
        plan=dict(mode=mode,total_gib=64,format_android=mode!='reinstall',changes_gpt=mode!='reinstall',
                  previous_logs_must_be_backed_up=False)
        self.j.data['install_mode']=mode
        save(self.root/'partition-plan.json',plan);save(self.root/'erase-consent.json',dict(mode=mode,total_gib=64,
            device_serial_sha256=sha(b'test'),old_installation_backup_required=False))
        s=self.j.data['steps'];s['plan']=dict(status='done',result=plan);s['format']=dict(status='done',result={'android_formatted':plan['format_android']})
        for name in ('write-gpt','recovery-refresh','recovery-enter'):s.pop(name,None)
        if mode!='reinstall':s['write-gpt']=dict(status='done',result={'status':'both-copies-readback-verified'})
        phase='recovery-enter' if mode=='reinstall' else 'recovery-refresh'
        s[phase]=dict(status='done',result={'boot_id':self.boot})
        save(self.root/'recovery-usb'/phase,dict(phase='verified',boot_id=self.boot,image_sha256='image'))
        save(self.root/'recovery-selection.json',dict(sha256='image'))
        s['payload-write']=dict(status='failed',destructive=True,error=self.message)
    def rec(self):
        return dict(kind='first-system-image-host-adb',binding=p.binding(self.root,self.j),prefix_bytes=16*MIB,
                    prefix_sha256=sha(b'A'*(16*MIB)),source_name=self.item['filename'],source_offset=MIB,source_sha256=self.item['sha256'])
    def test_binding_covers_fresh_and_both_rebuild_modes(self):
        for mode in ('fresh','reinstall','resize'):
            self.fixture_mode(mode);self.assertEqual(p.binding(self.root,self.j)['mode'],mode)
        self.j.data['steps']['format']['status']='failed'
        with self.assertRaisesRegex(RuntimeError,'格式化'):p.binding(self.root,self.j)
    def test_error_or_missing_evidence_never_authorizes_continuation(self):
        with self.assertRaisesRegex(RuntimeError,'证据'):p.evidence(self.root,self.j)
        save(self.root/p.EVIDENCE,self.rec());self.assertTrue(p.evidence(self.root,self.j))
        self.j.data['steps']['payload-write']['error']='remote write I/O error'
        with self.assertRaisesRegex(RuntimeError,'ADB'):p.evidence(self.root,self.j)
    def test_no_backup_reinstall_resume_rejects_backup_consent_and_stray_backup(self):
        self.fixture_mode('reinstall')
        self.assertNotIn('write-gpt',self.j.data['steps'])
        original=(self.root/'erase-consent.json').read_bytes()
        self.assertEqual(p.binding(self.root,self.j)['mode'],'reinstall')
        consent=load(self.root/'erase-consent.json');consent['old_installation_backup_required']=True
        save(self.root/'erase-consent.json',consent)
        with self.assertRaisesRegex(RuntimeError,'备份策略'):p.binding(self.root,self.j)
        (self.root/'erase-consent.json').write_bytes(original);(self.root/'old-install-backup').mkdir()
        with self.assertRaisesRegex(RuntimeError,'已有旧安装'):p.binding(self.root,self.j)
    def test_legacy_backup_policy_stays_bound_in_resume(self):
        for mode in ('reinstall','resize'):
            self.fixture_mode(mode)
            plan=load(self.root/'partition-plan.json');plan['previous_logs_must_be_backed_up']=True
            save(self.root/'partition-plan.json',plan);self.j.data['steps']['plan']['result']=plan
            consent=load(self.root/'erase-consent.json');consent['old_installation_backup_required']=True
            save(self.root/'erase-consent.json',consent)
            self.assertEqual(p.binding(self.root,self.j)['mode'],mode)
    def test_prefix_reads_device_and_rejects_mismatch(self):
        rec=self.rec();self.d.read.return_value=b'NABUINIT'+bytes(4088)
        with patch.object(p,'read_required',return_value=rec['prefix_sha256'].encode()+b'  -\n'):
            p.verify_prefix(self.d,self.root,rec)
        with patch.object(p,'read_required',return_value=b'0'*64+b'  -\n'):
            with self.assertRaisesRegex(RuntimeError,'设备前缀'):p.verify_prefix(self.d,self.root,rec)
        self.d.shell.assert_not_called()
    def test_changed_boot_or_committed_header_blocks_resume(self):
        rec=self.rec();self.d.pin=('test','another-boot')
        with self.assertRaisesRegex(RuntimeError,'Recovery'):p.verify_prefix(self.d,self.root,rec)
        self.d.pin=('test',self.boot);self.d.read.return_value=b'SHNGROOT'+bytes(4088)
        with self.assertRaisesRegex(RuntimeError,'系统头'):p.verify_prefix(self.d,self.root,rec)
    def test_suffix_writer_never_resends_prefix_and_checks_full_image(self):
        w=deploy.Writer(self.d,self.root)
        with patch.object(w,'bytes') as write,patch.object(w,'range_hash',return_value=self.item['sha256']) as check:
            result=w.file(self.source,'/dev/block/sda36',MIB,64<<30,self.item['sha256'],start_bytes=16*MIB)
        write.assert_called_once();self.assertEqual(write.call_args.args[0],b'B'*(16*MIB))
        self.assertEqual(write.call_args.args[2],17*MIB);check.assert_called_once_with('/dev/block/sda36',MIB,32*MIB)
        self.assertEqual(result['bytes'],32*MIB)
    def test_cancel_does_not_write(self):
        with patch.object(p,'review',return_value=self.rec()),patch.object(deploy,'write_payloads') as writer:
            with self.assertRaisesRegex(RuntimeError,'未确认'):p.run(self.root,self.j,self.d,lambda _:'')
        writer.assert_not_called();self.assertNotIn(p.STEP,self.j.data['steps'])
    def test_repair_success_preserves_failure_and_has_independent_receipt(self):
        rec=self.rec();save(self.root/p.EVIDENCE,rec);old=copy.deepcopy(self.j.data['steps']['payload-write'])
        def write(*args,**kwargs):
            self.assertEqual(kwargs['resume_prefix'],rec)
            save(self.root/'output/installation.json',{'ready':True});save(self.root/'output/preparation.json',{'prepared':True})
            return dict(status='installed-and-readback-verified')
        with patch.object(p,'review',return_value=rec),patch.object(deploy,'prepare_rebuild_esp'),patch.object(deploy,'write_payloads',side_effect=write) as w:
            p.run(self.root,self.j,self.d,lambda _:'yes');self.assertTrue(p.recovered_payload(self.root,self.j));w.assert_called_once()
        self.assertEqual(self.j.data['steps']['payload-write'],old)
        with self.assertRaisesRegex(RuntimeError,'不能重复'):p.untouched(self.root,self.j)
    def test_failed_continuation_cannot_be_replayed(self):
        rec=self.rec();save(self.root/p.EVIDENCE,rec)
        with patch.object(p,'review',return_value=rec),patch.object(deploy,'prepare_rebuild_esp'),patch.object(deploy,'write_payloads',side_effect=RuntimeError('unknown write')):
            with self.assertRaisesRegex(RuntimeError,'unknown'):p.run(self.root,self.j,self.d,lambda _:'yes')
        with self.assertRaisesRegex(RuntimeError,'不能重复'):p.untouched(self.root,self.j)
        with self.assertRaisesRegex(RuntimeError,'禁止重做'):p.recovered_payload(self.root,self.j)
    def test_chunk_progress_saved_before_write_and_after_readback(self):
        self.d.pin=('test',self.boot);self.d.adb_call.return_value=b'';data=bytes(4096);w=deploy.Writer(self.d,self.root);w.progress=self.root/'payload-write-progress.json';states=[]
        def shell(cmd,**kwargs):states.append(load(w.progress)['phase']);return b''
        self.d.shell.side_effect=shell
        with patch.object(deploy,'query',return_value=sha(data).encode()+b'  chunk'),patch.object(w,'range_hash',return_value=sha(data)):
            w.bytes(data,'/dev/block/sda36',0,4096)
        self.assertEqual(states,['write-about-to-send']);self.assertEqual(load(w.progress)['phase'],'chunk-readback-verified')

    def test_systemos_resume_requires_full_previous_os_readback(self):
        second=self.root/'system/20F66-SystemOS.apfs';second.write_bytes(b'C'*(16*MIB)+b'D'*(16*MIB))
        item=dict(filename=second.name,offset=64*MIB,bytes=32*MIB,sha256=digest(second))
        save(self.root/'configs/selected-layout.json',dict(system_windows=[self.item,item]))
        rec=self.rec();rec.update(source_index=1,source_name=item['filename'],source_offset=item['offset'],source_sha256=item['sha256'],
            prefix_sha256=sha(b'C'*(16*MIB)),completed_windows=[self.item])
        self.d.read.return_value=b'NABUINIT'+bytes(4088)
        with patch.object(p,'read_required',side_effect=[self.item['sha256'].encode(),rec['prefix_sha256'].encode()]) as read:
            p.verify_prefix(self.d,self.root,rec)
        self.assertEqual(read.call_count,2)
        with patch.object(p,'read_required',return_value=b'0'*64):
            with self.assertRaisesRegex(RuntimeError,'之前系统窗口'):p.verify_prefix(self.d,self.root,rec)

    def test_preserved_progress_requires_exact_evidence_and_is_not_overwritten(self):
        rec=self.rec();row=dict(phase='upload-started',boot_id=self.boot,path='/dev/block/sda36',offset=17*MIB,bytes=16*MIB,sha256='chunk')
        save(self.root/'payload-write-progress.json',row);rec.update(upload_not_dispatched=True,chunk={'bytes':16*MIB,'sha256':'chunk'})
        rec['prior_progress_sha256']=digest(self.root/'payload-write-progress.json');save(self.root/p.EVIDENCE,rec)
        before=(self.root/'payload-write-progress.json').read_bytes();p.untouched(self.root,self.j)
        self.assertEqual(before,(self.root/'payload-write-progress.json').read_bytes())
        save(self.root/'payload-write-progress.json',dict(row,phase='write-about-to-send'))
        with self.assertRaisesRegex(RuntimeError,'进度变化'):p.untouched(self.root,self.j)
