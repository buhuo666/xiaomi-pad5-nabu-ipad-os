from pathlib import Path
import contextlib,tempfile,tomllib,unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
import daily_gpu_update as u
from core import save,sha
from test_daily_menu import fixture

class DailyGpuUpdateTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name)
        self.old=u.menu.daily_menu(fixture());self.new=u.target_menu(self.old)
        self.p=dict(original=u.OLD,serial='TEST',adt=sha(b'adt'),updated=self.new,
                    menus={sha(self.old):self.old},kernel=Path('fixed-kernel'))
        self.d=Mock();self.d.mode.return_value='recovery';self.d.recovery=True;self.d.pin=('boot',)
    def test_only_first_kernel_changes(self):
        a=tomllib.loads(self.old.decode());b=tomllib.loads(self.new.decode())
        self.assertNotEqual(a['entry'][0]['path'],b['entry'][0]['path'])
        a['entry'][0]['path']=chr(92)+u.ALT.replace('/',chr(92))
        self.assertEqual(a,b)
        self.assertIn('nabu-log-slot=1',b['entry'][1]['args']);self.assertNotIn('nabu-log-',b['entry'][0]['args'])
    def simulate(self,observations,confirm='1'):
        responses=iter(observations)
        def read(d,cmd,**kw):return u.NEW.encode()+b'  kernel' if cmd.startswith('sha256sum ') else next(responses).encode()
        def action(cmd,**kw):
            if 'mount -t vfat -o rw,' in cmd:
                self.assertNotIn('sda36',cmd);self.assertIn('sda35',cmd);return b'installed'
            return b''
        self.d.shell.side_effect=action
        g=SimpleNamespace(entries=[dict(name='nabu_esp',index=35,start=1,end=10)])
        with patch.object(u,'Transport',return_value=self.d),patch.object(u,'read_number',return_value=40960),patch.object(u,'query',side_effect=read),patch.object(u.deploy,'assert_recovery'),patch.object(u.deploy,'same_gpt'),patch.object(u.deploy,'saved_gpt',return_value=g),patch.object(u.recovery_checks,'fat32_readback'):
            u.update(self.root,self.p,lambda _:confirm)
    def test_decline_and_unknown_menu_do_not_write(self):
        self.simulate([sha(self.old)],'0');self.d.shell.assert_not_called();self.d.adb_call.assert_not_called()
        with self.assertRaisesRegex(RuntimeError,'菜单不匹配'):self.simulate(['unknown'])
        self.d.shell.assert_not_called()
    def test_interrupted_update_requires_readback_and_never_replays(self):
        out=self.root/'output/daily-gpu-r14';save(out/'write-intent.json',{'intent':True})
        with self.assertRaisesRegex(RuntimeError,'未完成写入'):self.simulate([sha(self.old)])
        self.d.shell.assert_not_called()
        self.simulate(['installed']);self.d.shell.assert_not_called();self.assertTrue((out/'readback.json').is_file())
    def test_success_verifies_publication_and_idempotence(self):
        self.simulate([sha(self.old),'installed']);writes=self.d.shell.call_count
        self.assertTrue(writes);self.simulate(['installed']);self.assertEqual(writes,self.d.shell.call_count)
        self.assertEqual((self.root/'output/daily-gpu-r14/original-menu.toml').read_bytes(),self.old)
    def test_non_recovery_and_current_kernel_do_not_start_recovery(self):
        self.d.mode.return_value='android'
        with self.assertRaisesRegex(RuntimeError,'TWRP'):self.simulate([])
        self.d.adb_call.assert_not_called();self.d.wait_recovery.assert_not_called()
        self.p['original']=u.NEW
        with patch.object(u,'Transport') as t:u.update(self.root,self.p);t.assert_not_called()

