import itertools,re,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import android_radios as r
import usb_link as u
from core import load,save
from recovery_checks import shell_result

def frame(line,rc=0):
    return (line+'\nNABU_RADIO_RC='+str(rc)+'\n').encode()

class Device:
    serial='test-unit';recovery=False;pin=('test-unit','hw','_a','soc',False,'boot1')
    def __init__(self,wifi='off',bt='off'):
        self.states={'wifi':wifi,'bluetooth':bt};self.writes=[];self.fault=None;self.accept=True;self.reads=[]
    def query(self,cmd,**kw):
        name=next(n for n,v in r.SOURCES.items() if v==cmd);self.reads.append(name)
        state=self.states[name]
        if name=='wifi':return frame('Wifi is '+('disabled' if state=='off' else 'enabled'))
        return frame('  state: '+state.upper())
    def shell(self,cmd):
        self.writes.append(cmd)
        name=cmd.split()[1]
        if self.accept:self.states[name]='off'
        if self.fault:raise self.fault
        return b''
    def disable_android_radio(self,name):return self.shell('svc '+name+' disable')

class AndroidRadioTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);self.root=Path(temp.name)
        self.elapsed=0
        t=patch('usb_link.time.monotonic',side_effect=lambda:self.elapsed);t.start();self.addCleanup(t.stop)
        s=patch('usb_link.time.sleep',side_effect=self.tick);s.start();self.addCleanup(s.stop)
    def tick(self,seconds):self.elapsed+=seconds
    def test_exact_094814_before_receipt_is_preserved_and_no_commands_sent(self):
        before=self.root/'target-inputs/radio-before.json'
        save(before,dict(wifi='Wifi is disabled',bluetooth='state: OFF\nFailed to write while dumping service bluetooth_manager: Broken pipe'))
        data=before.read_bytes();d=Device()
        v=r.radios_off(d,self.root)
        self.assertTrue(v['legacy_observe_only']);self.assertEqual((v['commands'],d.writes,before.read_bytes()),([],[],data))
    def test_fresh_all_combinations_only_disable_radios_observed_on(self):
        for wifi,bt in itertools.product(('on','off'),repeat=2):
            with self.subTest(wifi=wifi,bt=bt):
                root=self.root/(wifi+'-'+bt);d=Device(wifi,bt);v=r.radios_off(d,root)
                want=['svc '+k+' disable' for k,st in zip(('wifi','bluetooth'),(wifi,bt)) if st=='on']
                self.assertEqual((d.writes,v['commands']),(want,want));self.assertTrue(v['wifi_off'] and v['bluetooth_off'])
    def test_readiness_retry_at_120_then_service_available_no_mutations(self):
        d=Device();query=d.query
        def read(cmd,**kw):
            if cmd==r.WIFI_STATE and self.elapsed<122:return frame('NABU_RADIO_PENDING',2)
            return query(cmd,**kw)
        seen=[]
        with patch.object(d,'query',side_effect=read),patch('builtins.input',side_effect=lambda _:(seen.append(self.elapsed),'1')[1]):
            r.radios_off(d,self.root)
        self.assertEqual(seen,[120]);self.assertEqual(d.writes,[])
    def test_binder_error_after_applied_disable_is_not_replayed(self):
        for name in ('wifi','bluetooth'):
            with self.subTest(name=name):
                d=Device();d.states[name]='on'
                d.fault=u.RemoteCommandError('Android',2,f'cmd: Failure calling service {name}: Failed transaction (2147483646)')
                v=r.radios_off(d,self.root/name)
                self.assertEqual(d.writes,['svc '+name+' disable']);self.assertEqual(v['actions'][name],'binder-reply-unconfirmed')
    def test_lost_usb_reply_uses_live_off_without_resending_or_waiting_for_ticket(self):
        from test_usb_link import Device as Wire
        d=Wire(self.root);d.wait_android();radio=Device('on');calls=[]
        def reply(cmd,timeout):
            if cmd=='svc wifi disable':
                calls.append(cmd);radio.states['wifi']='off';raise u.RecoveryReplyLost('lost reply')
            return old(cmd,timeout)
        old=d._guarded
        with patch.object(d,'query',side_effect=radio.query),patch.object(d,'_guarded',side_effect=reply),patch('builtins.input') as menu:
            v=r.radios_off(d,self.root)
        self.assertEqual(calls,['svc wifi disable']);self.assertEqual(v['actions']['wifi'],'usb-reply-unconfirmed');menu.assert_not_called()
    def test_ambiguous_still_on_cancel_resume_then_manual_off_never_resends(self):
        d=Device('on');d.accept=False
        d.fault=u.RemoteCommandError('Android',2,'cmd: Failure calling service wifi: Failed transaction (2147483646)')
        with patch('builtins.input',return_value='0'),self.assertRaises(u.Cancelled):r.radios_off(d,self.root)
        self.assertEqual(self.elapsed,120);self.assertFalse((self.root/'target-inputs/radio-off.json').exists())
        def manual(_):
            d.states['wifi']='off';return '1'
        with patch('builtins.input',side_effect=manual):r.radios_off(d,self.root)
        self.assertEqual(self.elapsed,240);self.assertEqual(d.writes,['svc wifi disable'])
    def test_legacy_ambiguous_action_never_reissued_when_enabled(self):
        save(self.root/'target-inputs/radio-before.json',dict(wifi='Wifi is enabled',bluetooth='state: OFF'))
        d=Device('on')
        with patch('builtins.input',return_value='0'),self.assertRaises(u.Cancelled):r.radios_off(d,self.root)
        self.assertFalse(d.writes)
    def test_permanent_failure_keeps_android_error_and_blocks_identity(self):
        d=Device('off','on');d.accept=False;d.fault=u.RemoteCommandError('Android',2,'Permission denied')
        with patch('builtins.input') as menu,self.assertRaisesRegex(u.RemoteCommandError,'Android.*Permission denied'):r.radios_off(d,self.root)
        menu.assert_not_called();self.assertFalse((self.root/'target-inputs/radio-off.json').exists())
    def test_ambiguous_transient_partial_and_denied_are_not_off(self):
        for lines,rc,exc in [('NABU_RADIO_PENDING\nstate: OFF',2,u.Pending),('mState: 10\nstate: ON',0,u.Pending),('state: TURNING_OFF',0,u.Pending),('',0,u.Pending),('NABU_RADIO_DENIED\nstate: OFF',0,RuntimeError),('NABU_RADIO_UNSUPPORTED',127,RuntimeError),('state: OFF',3,u.RemoteCommandError)]:
            with self.subTest(lines=lines),self.assertRaises(exc):r.parse_state('bluetooth',frame(lines,rc))
        with self.assertRaisesRegex(RuntimeError,'结束标记'):r.parse_state('bluetooth',b'state: OFF\n')
        self.assertEqual(r.parse_state('bluetooth',frame('mState: 10')),'off')
    def test_r5_error_message_is_labeled_by_real_execution_environment(self):
        data=b'cmd: Failure calling service wifi: Failed transaction (2147483646)\nTAG:2\n'
        for is_rec,label in [(False,'Android'),(True,'Recovery')]:
            d=u.Transport(self.root,'unit');d.recovery=is_rec
            def reply(*args,**kw):return data.replace(b'TAG',re.search(r'NABU_RC_[a-f0-9]{32}',args[-1])[0].encode())
            with patch.object(d,'_adb',side_effect=reply),self.assertRaises(u.RemoteCommandError) as c:d._shell('query')
            self.assertEqual((c.exception.environment,c.exception.rc),(label,2))
            with self.assertRaises(u.RemoteCommandError) as saved:shell_result(data,'TAG',label)
            self.assertEqual(saved.exception.detail,c.exception.detail)
    def test_private_boot_binding_required_even_when_radios_are_off(self):
        d=Device();d.recovery=True
        with self.assertRaisesRegex(RuntimeError,'Android/root'):r.radios_off(d,self.root)
        self.assertFalse(d.reads or d.writes)
