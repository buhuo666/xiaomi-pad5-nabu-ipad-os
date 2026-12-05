import contextlib,json,tempfile,tomllib,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from core import load,save,sha
import daily_boot as db

def fixture():
    k=r'\EFI\Nabu16\Payloads\kernel.macho';stub=r'\EFI\Nabu16\Payloads\bootstrap'
    entries=[dict(id=n,title=n,type='xnu',path=k,initrd=stub+suffix,
                  args='nabu-log-slot=1 nabu-data=1 nabu-test-package=GPU365 nabu-log-span=8 nabu-wireless=5')
             for n,suffix in [('nabu365-setup','-install.apfs'),('nabu8796','.apfs')]]
    entries.append({'id':'reset','type':'action','action':'reset'})
    return ('[boot]\r\ndefault = "nabu365-setup"\r\n'+''.join('[[entry]]\r\n'+''.join(k+' = '+json.dumps(v)+'\r\n' for k,v in e.items()) for e in entries)).encode()

class DailyMenuTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name)
        self.old=fixture();self.new=db.daily_menu(self.old)
        p=self.root/'output/chain'/db.MENU;p.parent.mkdir(parents=True);p.write_bytes(self.old)
        self.row={'path':db.MENU,'bytes':len(self.old),'sha256':sha(self.old)}
        save(self.root/'output/deployment.json',{'status':'deployed-and-readback-verified','files':[self.row]})
        save(self.root/'deployment-state.json',{'profile_name':'GPU365','serial':'unit','steps':{'esp-write':{'status':'done'}}})
        self.remote=self.old;self.writes=0
    def test_daily_menu_idempotent_and_preserves_diagnostic_entries(self):
        m=tomllib.loads(self.old.decode());r=tomllib.loads(self.new.decode())
        self.assertEqual([e['title'] for e in r['entry']],['iPadOS - No Log','iPadOS - With Log','Return to Android'])
        self.assertEqual(r['entry'][1],dict(m['entry'][0],title='iPadOS - With Log'));self.assertEqual(r['boot']['default'],db.DAILY)
        self.assertEqual(r['entry'][2],dict(m['entry'][2],title='Return to Android'))
        self.assertEqual(r['entry'][0]['initrd'],m['entry'][0]['initrd'])
        self.assertEqual(r['entry'][0]['args'],'nabu-data=1 nabu-test-package=GPU365 nabu-wireless=5')
        self.assertEqual(self.new,db.daily_menu(self.new))
    def test_preserves_original_assembly_evidence_for_r4_resume(self):
        rows,files=db.prepare_esp_menu(self.root,{'trial':'GPU365','files':[self.row]})
        self.assertEqual(files[db.MENU].read_bytes(),self.new)
        self.assertEqual((self.root/'output/chain'/db.MENU).read_bytes(),self.old)
        self.assertEqual(rows[0]['sha256'],sha(self.new));self.assertEqual(self.row['sha256'],sha(self.old))
    def run_repair(self,answer):
        t=self
        class D:
            recovery=False
            def mode(self):return 'android'
            def wait_android(self):pass
            def read(self,p,off,size):
                t.assertEqual((p,off,size),('/dev/block/sda35',0,4096));return bytes(4096)
            def query(self,c):
                t.assertIn('mount -t vfat -o ro,',c);return sha(t.remote).encode()
            def shell(self,c,**kw):
                t.assertIn('mount -t vfat -o rw,',c)
                t.assertIn(sha(t.remote),c);t.assertIn('mv -f "$t" "$f"',c);t.assertNotIn('dd of=',c)
                t.writes+=1;t.remote=t.new;return sha(t.new).encode()
        g=SimpleNamespace(entries=[dict(name='nabu_esp',index=35,start=10,end=19)])
        with patch.object(db,'Transport',return_value=D()),patch.object(db,'read_number',return_value=40960),\
                patch('deploy.same_gpt'),patch('deploy.saved_gpt',return_value=g),patch('recovery_checks.fat32_readback'):
            db.repair(self.root,lambda _:answer)
    def test_apply_only_once_and_keep_backups_and_all_original_receipts(self):
        before=(self.root/'output/deployment.json').read_bytes()
        self.run_repair('1');self.run_repair('1')
        self.assertEqual(self.writes,1);p=self.root/'output/menu-repair-r13'
        self.assertEqual((p/'original-unixnu.toml').read_bytes(),self.old)
        self.assertEqual((self.root/'output/deployment.json').read_bytes(),before)
    def test_unknown_current_menu_or_declined_confirmation_never_writes(self):
        self.run_repair('0');self.assertEqual(self.writes,0)
        self.remote=b'changed'
        with self.assertRaisesRegex(RuntimeError,'原部署收据不同'):self.run_repair('1')
        self.assertEqual(self.writes,0)
    def test_unexpected_log_parameters_are_not_removed_by_guesswork(self):
        for v in (b'nabu-log-span=9',b'nabu-log-span=8 nabu-log-span=8'):
            with self.assertRaisesRegex(RuntimeError,'日志参数不符'):db.daily_menu(self.old.replace(b'nabu-log-span=8',v))
    def test_deployed_four_entry_menu_and_verified_prior_repair_migrate(self):
        daily=dict(tomllib.loads(self.new.decode())['entry'][0],title='GPU365 - iPadOS (daily boot)')
        block='[[entry]]\r\n'+''.join(k+' = '+json.dumps(v)+'\r\n' for k,v in daily.items())
        four=self.old.replace(b'default = "nabu365-setup"',b'default = "nabu365-daily"').replace(b'[[entry]]',block.encode()+b'[[entry]]',1)
        self.assertEqual(db.daily_menu(four),self.new)
        self.remote=four
        with self.assertRaisesRegex(RuntimeError,'原部署收据不同'):self.run_repair('1')
        prior=self.root/'output/daily-menu-repair';prior.mkdir();(prior/'daily-unixnu.toml').write_bytes(four)
        save(prior/'readback.json',dict(status='daily-menu-verified',old_sha256=sha(self.old),menu_sha256=sha(four)))
        self.run_repair('1');self.assertEqual(self.remote,self.new)
        self.assertEqual((prior/'daily-unixnu.toml').read_bytes(),four)
    def test_wrong_android_action_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError,'返回项'):db.daily_menu(self.old.replace(b'action = "reset"',b'action = "poweroff"'))
