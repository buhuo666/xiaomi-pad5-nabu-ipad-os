"""Offline tests for a leftover private read-only Recovery ESP mount."""
import tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
import re
import deploy
import esp_preflight as esp
from core import load,save,sha
from test_daily_menu import fixture
from test_recovery_checks import fat_fixture

BOOT='00000000-0000-4321-aaaa-000000000001'
POINT='/tmp/nabu-menu-'+'a'*32
ROW=f'42 33 259:19 / {POINT} ro,nosuid,nodev,noexec,relatime shared:25 - vfat /dev/block/sda35 ro,fmask=0000'

def state(*rows):
    return ('259:19\n'+'\n'.join(rows or ('FREE',))+'\nEND\n').encode()

class EspPreflightTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name)
        self.d=Mock();self.d.recovery=True;self.d.pin=('test',BOOT);self.d.read.return_value=fat_fixture()
        self.g=SimpleNamespace(sector=4096,entries=[dict(name='nabu_esp',index=35,start=1024,end=1024+(1<<20)-1)])
        self.file=self.root/'esp-preflight'/(BOOT+'-42.json')
        self.menu=fixture()
    def run_check(self,responses,action=b'RELEASED',phase='backup'):
        data=iter(responses);self.d.shell.side_effect=action if isinstance(action,Exception) else None
        self.d.shell.return_value=action
        with patch.object(esp,'query',side_effect=lambda *a,**kw:next(data)):
            esp.prepare(self.d,self.root,self.g,phase)
    def test_free_does_not_open_fat_or_dispatch_umount(self):
        self.run_check([state()]);self.d.shell.assert_not_called();self.d.read.assert_not_called()
        self.assertFalse(self.file.exists())
    def test_only_tool_private_readonly_mount_can_be_considered(self):
        self.assertEqual(esp.classify(state(ROW)),(ROW,'42',POINT))
        for dirty in (ROW.replace(POINT,'/esp'),ROW.replace('ro,nosuid','rw,nosuid'),ROW.replace('ro,fmask','rw,fmask'),
                      ROW.replace('nodev,',''),ROW.replace('vfat','ext4'),ROW.replace('/dev/block/sda35','/dev/block/sda36'),
                      ROW.replace(' / /tmp',' /EFI /tmp'),ROW.replace('259:19','8:35')):
            with self.subTest(row=dirty):
                with self.assertRaises(RuntimeError):self.run_check([state(dirty)])
        with self.assertRaises(RuntimeError):self.run_check([state(ROW,ROW)])
        with self.assertRaises(RuntimeError):self.run_check([b'259:19\n'])
        self.d.shell.assert_not_called()
    def test_stale_menu_readback_must_match_before_single_normal_unmount(self):
        self.run_check([state(ROW),self.menu,b'READY\n',state()])
        self.assertEqual(load(self.file)['status'],'released-and-verified')
        c=self.d.shell.call_args.args[0];self.assertIn('umount "$m"',c);self.assertNotIn('umount -',c)
        self.assertIn(sha(self.menu),c);self.assertIn(BOOT,c);self.assertIn(ROW,c)
        self.run_check([state()],phase='format');self.assertEqual(self.d.shell.call_count,1)
    def test_unknown_menu_invalid_fat_and_active_user_do_not_unmount(self):
        with self.assertRaises((ValueError,RuntimeError,KeyError)):self.run_check([state(ROW),b'[bogus]'])
        with self.assertRaises(RuntimeError):self.run_check([state(ROW),self.menu,b'other process'])
        self.d.read.return_value=bytes(4096)
        with self.assertRaises(RuntimeError):self.run_check([state(ROW)])
        self.d.shell.assert_not_called()
    def test_unacknowledged_release_is_not_retried_if_still_mounted(self):
        with self.assertRaisesRegex(RuntimeError,'lost reply'):self.run_check([state(ROW),self.menu,b'READY'],RuntimeError('lost reply'))
        self.assertEqual(load(self.file)['status'],'release-about-to-send')
        with self.assertRaisesRegex(RuntimeError,'不自动重发'):self.run_check([state(ROW),self.menu,b'READY'])
        self.assertEqual(self.d.shell.call_count,1)
    def test_foreign_remount_after_release_blocks_and_busy_does_not_force(self):
        with self.assertRaisesRegex(RuntimeError,'仍被使用'):self.run_check([state(ROW),self.menu,b'READY'],b'EBUSY\nREFUSED\n')
        self.assertEqual(load(self.file)['status'],'refused-busy')
        with self.assertRaises(RuntimeError):
            self.run_check([state(ROW),self.menu,b'READY',state(ROW.replace(POINT,'/other'))])
        self.assertEqual(load(self.file)['status'],'release-about-to-send')
    def test_geometry_and_recovery_identity_are_required(self):
        self.d.recovery=False
        with self.assertRaises(RuntimeError):self.run_check([])
        self.d.recovery=True;self.g.entries[0]['index']=34
        with self.assertRaises(RuntimeError):self.run_check([])
        self.d.shell.assert_not_called()

    def test_android_format_not_sent_when_esp_becomes_busy(self):
        r=self.root;g=SimpleNamespace(entries=[dict(index=i,name=n,start=1,end=10) for i,n in ((31,'userdata'),(35,'nabu_esp'),(36,'nabu_system'))])
        save(r/'partition-plan.json',dict(format_android=True))
        def link(d,c):
            n=c.rsplit('/',1)[-1];i=next(e['index'] for e in g.entries if e['name']==n)
            return f'/dev/block/sda{i}'.encode()
        with patch.multiple(deploy,assert_recovery=lambda *a:None,same_gpt=lambda *a:None,saved_gpt=lambda *a:g,
                            query=link,read_number=lambda *a:40960),patch.object(esp.checks,'assert_unclaimed',side_effect=RuntimeError('mounted')):
            with self.assertRaisesRegex(RuntimeError,'mounted'):deploy.format_android_esp(self.d,r)
        self.d.shell.assert_not_called()

    def test_esp_file_stage_unmounts_own_id_and_reports_only_after_readback(self):
        for bad in (True,False):
            with self.subTest(bad=bad),tempfile.TemporaryDirectory() as t:
                root=Path(t);out=root/'output';file=out/'chain/EFI/test';file.parent.mkdir(parents=True);file.write_bytes(b'x')
                row=dict(path='EFI/test',sha256=sha(b'x'),bytes=1);save(out/'chain-manifest.json',dict(files=[row]))
                save(out/'preparation.json',dict(status='fixture'));save(root/'device/boot-fingerprints.json',{'boot':'x'})
                calls=[];d=Mock()
                def shell(cmd,**kw):
                    if 'mount -t vfat -o rw,' in cmd:
                        point=re.search(r'/tmp/nabu-esp-[0-9a-f]{32}',cmd).group()
                        calls.append('mount')
                        return f'52 33 259:19 / {point} rw,nosuid,nodev,noexec shared:41 - vfat /dev/block/sda35 rw\n'.encode()
                    self.assertIn('52 33 259:19 / /tmp/nabu-esp-',cmd)
                    if 'umount ' in cmd:calls.append('release')
                    return b''
                def read(d,cmd):
                    if cmd.startswith('cat '):return b'259:19'
                    self.assertIn('/proc/1/mountinfo',cmd);self.assertIn('sha256sum ',cmd);calls.append('read')
                    return (sha(b'other' if bad else b'x')+'  test').encode()
                d.shell.side_effect=shell
                with patch.multiple(deploy,assert_recovery=lambda *a:None,same_gpt=lambda *a:None,saved_gpt=lambda *a:None,
                                    query=read,boot_fingerprints=lambda *a:{'boot':'x'}),patch.object(deploy.identity,'verify'),\
                     patch.object(esp.checks,'assert_unclaimed',side_effect=lambda *a:calls.append('offline')):
                    if bad:
                        with self.assertRaisesRegex(RuntimeError,'读回不一致'):deploy.write_esp(d,root)
                    else:deploy.write_esp(d,root)
                self.assertEqual(calls,['offline','mount','read','release','offline'])
                self.assertEqual((out/'deployment.json').exists(),not bad)

