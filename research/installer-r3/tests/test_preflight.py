"""Host-only regression tests for the reported Recovery disconnect and IPSW selection."""
from pathlib import Path
import hashlib,plistlib,subprocess,tempfile,unittest,zipfile
from types import SimpleNamespace
from unittest.mock import patch
import itertools
from core import AdbDetached,Transport,load,save
import recovery_usb as rec
import ipsw_input

class Fake:
    serial='TEST-NABU';adb='bundled/adb.exe';recovery=True
    def __init__(self):
        self.fail=None;self.off=False;self.unmounts=self.removals=0;self.mapping=False;self.slot='_a';self.id='00000000-0000-4321-aaaa-000000000001';self.rows=None;self.restart=False;self.partial=False;self.mutated=True
    def run(self,cmd,timeout):
        assert cmd==[self.adb,'devices']
        return b'List of devices attached\n'+(self.rows if self.rows is not None else (self.serial+'\trecovery\n').encode())
    def shell(self,cmd,timeout):
        assert cmd.startswith('set -e; ') and cmd.endswith('; echo '+rec.END)
        assert not any(x in cmd for x in ('fastboot','dd if=','format data','adb reboot','dmsetup remove -f'))
        result=[]
        if 'kernel/random/boot_id' in cmd:result=['3.7','nabu','hw1',self.slot,'','0','12345',self.id]
        elif 'twrp unmount /data' in cmd:
            self.unmounts+=1
            if self.mutated:self.off=True
            self.maybe('unmount')
        elif 'state=off; for mi' in cmd:result=['off' if self.off else 'mounted']
        elif ' remove-if-idle ' in cmd:
            self.removals+=1
            if self.mutated:self.mapping=False
            self.maybe('remove')
        elif 'ls -1 /sys/class/block/sda31/holders' in cmd:
            self.maybe('holders');result=['dm-4'] if self.mapping else []
            if self.partial:return b''
        elif ' inspect ' in cmd:result=['NABU_DM_STATUS open=0']
        elif '/dm/name' in cmd and 'sl=' not in cmd:result=['userdata-test']
        elif 'sl=' in cmd:pass
        elif 'ls -A ' in cmd:assert self.off and not self.mapping
        else:assert 'test -d /sys/class/block/sda31/holders' in cmd,cmd
        return ('\n'.join(result+[rec.END])+'\n').encode()
    def maybe(self,tag):
        if self.fail!=tag:return
        self.fail=None
        if self.restart:self.id='ffffffff-0000-4321-aaaa-000000000001'
        raise AdbDetached("error: device 'TEST-NABU' not found")

class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        save(self.root/'device/target/inventory.json',dict(hardware_serial='hw1',soc_identity={'serial_number':12345},properties={'ro.boot.slot_suffix':'_a'}))
        helper=patch('recovery_usb.with_helper',side_effect=lambda *_:__import__('contextlib').nullcontext('/tmp/test-helper'));helper.start();self.addCleanup(helper.stop)
        self.old=SimpleNamespace(entries=[dict(name='userdata',index=31)]);self.dev=Fake()
    def prep(self):return rec.prepare(self.dev,self.root,self.old)
    def test_reported_holders_device_not_found_reconnects_without_second_unmount(self):
        self.dev.fail='holders';self.prep();rec.recheck(self.dev,self.root,self.old)
        r=load(self.root/'userdata-offline.json');self.assertEqual((self.dev.unmounts,r['transport_reconnections'],r['stage']),(1,1,'verified-offline'))
    def test_lost_unmount_reply_only_checks_actual_postcondition(self):
        self.dev.fail='unmount';self.prep();self.assertEqual(self.dev.unmounts,1)
        self.dev=Fake();self.dev.fail='unmount';self.dev.mutated=False
        with self.assertRaisesRegex(RuntimeError,'未得到确认'):self.prep()
        self.assertEqual(self.dev.unmounts,1);self.assertFalse((self.root/'gpt/write-progress.json').exists())
    def test_already_off_with_idle_mapping_lost_remove_reply(self):
        self.dev.off=True;self.dev.mapping=True;self.dev.fail='remove';self.prep()
        self.assertEqual((self.dev.unmounts,self.dev.removals),(0,1))
    def test_same_serial_different_boot_or_slot_and_missing_reply_fail_closed(self):
        self.dev.fail='holders';self.dev.restart=True
        with patch('usb_link.time.monotonic',side_effect=itertools.count(0,121).__next__),patch('usb_link.choose',side_effect=lambda s:(_ for _ in ()).throw(RuntimeError(s))),self.assertRaisesRegex(RuntimeError,'已重启'):self.prep()
        self.dev=Fake();self.dev.slot='_b'
        with patch('usb_link.time.monotonic',side_effect=itertools.count(0,121).__next__),patch('usb_link.choose',side_effect=lambda s:(_ for _ in ()).throw(RuntimeError(s))),self.assertRaisesRegex(RuntimeError,'槽位'):self.prep()
        self.dev=Fake();self.dev.partial=True
        with self.assertRaisesRegex(RuntimeError,'结束标记'):self.prep()
    def test_does_not_rebind_to_another_device_or_wait_forever(self):
        self.dev.rows=b'OTHER\trecovery\n'
        with patch('usb_link.time.monotonic',side_effect=itertools.count(0,121).__next__),patch('usb_link.choose',side_effect=lambda s:(_ for _ in ()).throw(RuntimeError(s))),self.assertRaisesRegex(RuntimeError,'不同或不唯一'):self.prep()
        self.dev.rows=b''
        with patch('usb_link.time.monotonic',side_effect=[100,221]),patch('usb_link.time.sleep'),patch('builtins.input',return_value='0'):
            with self.assertRaisesRegex(RuntimeError,'按选择终止'):self.prep()
    def test_post_confirmation_second_check_refuses_remount(self):
        self.prep();self.dev.off=False
        with self.assertRaisesRegex(RuntimeError,'挂载'):rec.recheck(self.dev,self.root,self.old)
        self.assertEqual(self.dev.unmounts,1)
    def test_transport_classifies_adb_stderr_not_echoed_command(self):
        def outcome(err):
            return lambda args,**kw:subprocess.CompletedProcess(args,4294967295,b'',err)
        device=Transport(self.root,'TEST-NABU',outcome(b"error: device 'TEST-NABU' not found\n"));device.recovery=True
        with self.assertRaises(AdbDetached):device._shell('ls /sys/class/block/sda31/holders')
        device.runner=outcome(b'ls: /sys/class/block/sda31/holders: Permission denied')
        with self.assertRaises(RuntimeError) as ctx:device._shell('ls /sys/class/block/sda31/holders')
        self.assertNotIsInstance(ctx.exception,AdbDetached)
    def test_manual_ipsw_uses_contents_not_filename_and_fails_before_device_work(self):
        def archive(p,product,dc):
            raw=plistlib.dumps({'ProductVersion':'16.5','ProductBuildVersion':'20F66','SupportedProductTypes':[product],'BuildIdentities':[{'Info':{'DeviceClass':dc,'RestoreBehavior':'Erase'},'Manifest':{k:{'Info':{'Path':s}} for k,s in [('OS','a.dmg'),('Cryptex1,SystemOS','b.dmg')]}}]})
            with zipfile.ZipFile(p,'w') as z:
                z.writestr('BuildManifest.plist',raw);z.writestr('a.dmg',b'a');z.writestr('b.dmg',b'b')
            return raw
        p=self.root/'renamed.ipsw';raw=archive(p,'iPad7,11','j171ap')
        cfg=dict(url='https://example.invalid/iPad_10.2_16.5_20F66_Restore.ipsw',product='iPad7,11',device_class='j171ap',version='16.5',build='20F66',total_bytes=p.stat().st_size,buildmanifest_sha256=hashlib.sha256(raw).hexdigest())
        self.assertEqual(ipsw_input.check(p,cfg)['device_class'],'j171ap')
        archive(p,'iPad7,3','j207ap')
        with self.assertRaisesRegex(ValueError,'iPad7,3.*iPad7,11'):ipsw_input.check(p,cfg)
        import main
        with patch.object(main,'provision') as prov,self.assertRaisesRegex(ValueError,'iPad7,3'):main.start(SimpleNamespace(ipsw=p))
        prov.assert_not_called()
    def test_ambiguous_prior_r2_write_is_blocked_before_any_device_access(self):
        import main
        from core import Journal
        j=Journal(self.root);j.data.update(profile_name='GPU365',profile={'trial':'GPU365'});j.data['steps']['write-gpt']={'status':'failed','destructive':True};j.flush()
        with patch.object(main,'provision',return_value=j),patch.object(main,'Transport') as tr,patch.object(main,'launch_resources') as launch,self.assertRaisesRegex(RuntimeError,'不会自动重做'):
            main.start(SimpleNamespace(ipsw=None,session=self.root,profile='GPU365'))
        tr.assert_not_called();launch.assert_not_called();self.assertEqual(load(self.root/'deployment-state.json')['steps'],j.data['steps'])
