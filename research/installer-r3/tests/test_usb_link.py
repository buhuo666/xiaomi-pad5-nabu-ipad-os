import contextlib,io,itertools,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import main,identity,recovery_checks,usb_link as u
from core import Journal,load,save

A='11111111-1111-4111-8111-111111111111'
R='22222222-2222-4222-8222-222222222222'

class Device(u.Transport):
    """Model mode switches explicitly. Every fastboot or shell action is counted."""
    def __init__(self,root):
        super().__init__(root,'unit');self.os='android';self.id=A;self.actions=[];self.lost=None;self.fault='';self.offline=0
    def run(self,args,timeout=120):
        if args[-1]!='devices':raise AssertionError(args)
        fb=args[0]==self.fastboot
        if self.offline:
            self.offline-=1;return b'' if fb else b'List of devices attached\n'
        if fb:return b'unit\tfastboot\n' if self.os=='fastboot' else b''
        state='recovery' if self.os=='recovery' else 'device'
        return b'List of devices attached\n'+(f'unit\t{state}\n'.encode() if self.os!='fastboot' else b'')
    def _adb(self,*args,timeout=120):
        if args==('reboot','bootloader'):
            self.actions.append('bootloader');self.os='fastboot';return b''
        if args[0]=='shell' and 'NABU_MODE' in args[1]:
            return b'TWRP\n\nNABU_MODE\n' if self.os=='recovery' else b'\n1\nNABU_MODE\n'
        raise AssertionError(args)
    def _fb(self,*args,timeout):
        if args[0]=='getvar':return args[1]+': '+{'product':'nabu','current-slot':'a','unlocked':'yes'}[args[1]]
        self.assertion(args[0]=='boot');self.actions.append('boot');self.os='recovery';self.id=R
        if self.fault=='boot-ack':raise u.AdbDetached('boot reply lost')
        return 'Booting OKAY'
    @staticmethod
    def assertion(value):assert value
    def _shell(self,cmd,timeout=120):
        if cmd==u.PIN_CMD:
            return ('nabu\nhardware\n\n_a\n'+('TWRP\n\n' if self.os=='recovery' else '\n1\n')+'0\n123\n'+self.id+'\n').encode()
        if self.lost and self.lost in cmd:
            self.lost=None;self.offline=2;raise u.AdbDetached("error: device 'unit' not found")
        if 'getprop ro.twrp.version' in cmd:return b'TWRP'
        return b'ok'

class USBLinkTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup);self.root=Path(folder.name)
        self.dev=Device(self.root)
        save(self.root/'device/target/inventory.json',{'adb_serial':'unit','hardware_serial':'hardware','properties':{'ro.boot.slot_suffix':'_a'},'soc_identity':{'serial_number':123}})
        save(self.root/'partition-plan.json',{'changes_gpt':True});save(self.root/'recovery-selection.json',{'sha256':'test'})
        self.t=0
        clock=patch('usb_link.time.monotonic',side_effect=lambda:self.t);clock.start();self.addCleanup(clock.stop)
        sl=patch('usb_link.time.sleep',side_effect=self.advance);sl.start();self.addCleanup(sl.stop)
    def advance(self,s):self.t+=s
    def verify_parts(self,s):
        for mod,name,cmd in ((main.deploy,'assert_recovery','assert checks'),(recovery_checks,'capability','tool checks'),(identity,'verify','persist checks')):
            s.enter_context(patch.object(mod,name,lambda d,*_,cmd=cmd:d.query(cmd)))
    def test_enter_recovers_at_each_check_with_exactly_one_boot(self):
        for at in ('assert checks','tool checks','persist checks','getprop ro.twrp.version'):
            with self.subTest(at=at),contextlib.ExitStack() as st:
                self.verify_parts(st);d=Device(self.root);d.wait_android();d.lost=at
                got=main.recovery_boot(d,self.root,self.root/'rec.img')
                self.assertEqual((d.actions,got['boot_id'],d.reconnections),(['bootloader','boot'],R,1))
                self.assertEqual(load(self.root/'recovery-usb/recovery-enter')['phase'],'verified')
    def test_boot_reply_lost_checks_destination_never_resends(self):
        d=self.dev;d.wait_android();d.fault='boot-ack'
        with contextlib.ExitStack() as st:
            self.verify_parts(st);self.assertEqual(main.recovery_boot(d,self.root,'rec')['boot_id'],R)
        self.assertEqual(d.actions,['bootloader','boot'])
    def test_resumed_verify_disconnect_checks_only_original_recovery(self):
        d=self.dev;d.os='recovery';d.id=R;d.lost='persist checks'
        j=Journal(self.root);j.data['steps']['recovery-enter']={'status':'failed','started':1,'error':'r4 disconnect'}
        save(self.root/'device/boot-fingerprints.json',{'boot_a':'ok'})
        old=d._shell
        def shell(cmd,timeout=120):
            if 'getprop ro.boot.slot_suffix' in cmd and cmd!=u.PIN_CMD:return b'_a'
            return old(cmd,timeout)
        with contextlib.ExitStack() as s:
            self.verify_parts(s);s.enter_context(patch.object(d,'_shell',side_effect=shell))
            s.enter_context(patch.multiple(main.deploy,same_gpt=lambda *_:None,saved_gpt=lambda *_:None,boot_fingerprints=lambda *_:{'boot_a':'ok'}))
            result=main.resume_recovery_verification(j,d,self.root,'rec')
        self.assertEqual((result['additional_boots'],d.actions,d.reconnections),(0,[],1))
        self.assertEqual(j.data['steps']['recovery-enter']['previous_attempt']['status'],'failed')
    def test_each_round_120_seconds_retry_then_terminate_no_total_retry_limit(self):
        observed=[]
        def answer(_):
            observed.append(self.t);return '0' if len(observed)==4 else '1'
        with patch('builtins.input',side_effect=answer),self.assertRaises(u.Cancelled):
            u.wait('设备',lambda:(_ for _ in ()).throw(u.Pending('absent')))
        self.assertEqual(observed,[120,240,360,480])
    def test_after_menu_reconnect_reaches_original_query(self):
        d=self.dev;d.offline=124
        with patch('builtins.input',return_value='1') as menu:self.assertEqual(d.wait_android(),A)
        menu.assert_called_once();self.assertEqual(d.actions,[])
    def test_recovery_returns_in_second_minute_without_prompt(self):
        d=self.dev;d.os='recovery';d.id=R;d.offline=119
        with patch('builtins.input') as menu:self.assertEqual(d.wait_recovery(),R)
        self.assertEqual(self.t,119);menu.assert_not_called();self.assertEqual(d.actions,[])
    def test_mode_requires_consistent_properties_for_both_adb_labels(self):
        for state,reply,expected in [('recovery',b'V-4 Mod Recovery by ArKT\r\n\r\nNABU_MODE\r\n','recovery'),
                ('device',b'TWRP\n0\nNABU_MODE\n','recovery'),('device',b'\n1\nNABU_MODE\n','android'),
                ('recovery',b'\n\nNABU_MODE\n',u.Pending),('recovery',b'\n1\nNABU_MODE\n',u.WrongLink),
                ('device',b'TWRP\n1\nNABU_MODE\n',u.WrongLink),('recovery',b'TWRP\n',u.RecoveryReplyLost)]:
            with self.subTest(state=state,reply=reply),patch.object(self.dev,'_adb',return_value=reply):
                if isinstance(expected,str):self.assertEqual(self.dev._mode_probe(state),expected)
                else:
                    with self.assertRaises(expected):self.dev._mode_probe(state)
    def test_helper_lost_ack_recovers_published_or_replaces_missing_tmpfs_copy(self):
        for published in (True,False):
            with self.subTest(published=published):
                d=Device(self.root);d.os='recovery';d.id=R;d.wait_recovery()
                starts=[];consumer=[]
                def send(dev,boot,folder,data):
                    assert dev is d and boot==R
                    starts.append(folder)
                    if len(starts)==1:raise u.RecoveryReplyLost('RAM ack lost')
                def status(cmd,**kw):
                    assert 'sha256sum' in cmd and 'remove-if-idle' not in cmd
                    return (recovery_checks.CHECKSUM+'  '+starts[0]+'/helper\n').encode() if published else b'missing\n'
                with patch.object(recovery_checks,'_send_helper',side_effect=send),patch.object(d,'query',side_effect=status),\
                        patch.object(recovery_checks,'_discard_helper'),patch.object(d,'shell',side_effect=AssertionError('ticket or mutation')),patch('builtins.input') as menu:
                    with recovery_checks.with_helper(d,R) as f:consumer.append(f)
                self.assertEqual(len(starts),1 if published else 2)
                self.assertEqual(consumer,[starts[-1]+'/helper']);self.assertFalse(d.actions);menu.assert_not_called()
    def test_helper_reconnect_refuses_different_boot_and_never_invokes_consumer(self):
        d=self.dev;d.id=R;d.os='recovery';d.wait_recovery()
        def lost(*args):d.id=A;raise u.AdbDetached('gone')
        with patch.object(recovery_checks,'_send_helper',side_effect=lost) as sends,patch('builtins.input',return_value='0'),self.assertRaises(u.Cancelled):
            with recovery_checks.with_helper(d,R):self.fail('consumer on another boot')
        sends.assert_called_once();self.assertEqual(self.t,120)
    def test_helper_consumer_failure_does_not_restart_staging_or_repeat_consumer(self):
        d=self.dev;d.id=R;d.os='recovery';d.wait_recovery()
        with patch.object(recovery_checks,'_send_helper') as sends,patch.object(recovery_checks,'_discard_helper'),self.assertRaisesRegex(RuntimeError,'consumer failed'):
            with recovery_checks.with_helper(d,R):raise RuntimeError('consumer failed')
        sends.assert_called_once()
    def test_ram_stream_uses_ascii_and_distinguishes_incomplete_from_corrupt(self):
        import base64,re
        d=self.dev;payload=b'\x00\x1a\x0d\x0a\xff'
        for response,rc,exc in [(b'NABU_RAM_READY',0,None),(b'NABU_RAM_SHORT',75,u.RecoveryReplyLost),
                                (b'RAM helper digest mismatch',74,u.RemoteCommandError)]:
            def run(args,timeout,stdin_bytes):
                self.assertEqual(args[1:5],['-s','unit','shell','-T'])
                self.assertEqual(base64.b64decode(stdin_bytes.strip(),validate=True),payload)
                tag=re.search('NABU_RC_[0-9a-f]{32}',args[-1])[0].encode()
                return response+b'\r\n\r\n'+tag+b':'+str(rc).encode()+b'\r\n'
            with self.subTest(rc=rc),patch.object(d,'run',side_effect=run):
                args=(d,R,'/tmp/nabu-udm-test',payload)
                if exc:
                    with self.assertRaises(exc):recovery_checks._send_helper(*args)
                else:recovery_checks._send_helper(*args)
    def test_rebooted_recovery_never_receives_pending_operation(self):
        d=self.dev;d.os='recovery';d.id=R;d.wait_recovery();d.id=A;d.lost='read me'
        with patch('builtins.input',return_value='0') as menu,self.assertRaises(u.Cancelled):d.query('read me')
        menu.assert_called_once();self.assertEqual(d.pin[-1],R);self.assertFalse(d.actions)
    def test_permanent_command_error_never_replayed_or_presented_as_disconnect(self):
        d=self.dev;d.wait_android()
        with patch.object(d,'_shell',side_effect=RuntimeError('remote exit 127')) as run,patch('builtins.input') as menu,self.assertRaisesRegex(RuntimeError,'127'):d.query('x')
        run.assert_called_once();menu.assert_not_called()
    def test_write_reply_lost_polls_ticket_and_preserves_binary_exit_output(self):
        d=self.dev;d.os='recovery';d.id=R;d.wait_recovery();calls=[]
        def run(cmd,timeout):
            calls.append(cmd)
            if 'FAKE_WRITE' in cmd:raise u.RecoveryReplyLost('empty')
            if 'test -f done' in cmd:return b'0\nverified\x00\n'
            if cmd.startswith('rm -f'):return b''
            raise AssertionError(cmd)
        with patch.object(d,'_guarded',side_effect=run):self.assertEqual(d.shell('FAKE_WRITE'),b'verified\x00\n')
        self.assertEqual(sum('FAKE_WRITE' in c for c in calls),1)
    def test_missing_ticket_prompts_until_cancel_never_dispatches_twice(self):
        d=self.dev;d.wait_android();calls=[]
        def run(cmd,timeout):
            calls.append(cmd)
            if 'FAKE_FORMAT' in cmd:raise u.AdbDetached('closed')
            if 'test -f done' in cmd:return b'pending\n'
            raise AssertionError(cmd)
        with patch.object(d,'_guarded',side_effect=run),patch('builtins.input',side_effect=['1','0']),self.assertRaises(u.Cancelled):
            d.shell('FAKE_FORMAT')
        self.assertEqual(sum('FAKE_FORMAT' in c for c in calls),1)
        self.assertEqual(self.t,240)
    def test_fastboot_read_can_reconnect_without_booting(self):
        d=self.dev;d.os='fastboot';d.offline=122
        with patch('builtins.input',return_value='1') as menu:d.wait_fastboot('_a')
        menu.assert_called_once();self.assertFalse(d.actions)
    def test_detach_forms_exclude_device_reported_failure(self):
        self.assertTrue(u.detached('FAILED (Status read failed (No such device))','unit',True))
        self.assertFalse(u.detached("FAILED (remote: 'no such device')",'unit',True))
        self.assertFalse(u.detached('ls: device offline: No such file','unit'))

    def host_error(self,d):
        error=('* daemon still not running\r\nadb: error: connect failed: cannot connect to daemon at tcp:5037: '
               'cannot connect to 127.0.0.1:5037: 连接尝试失败。 (10060)').encode()
        with patch.object(d,'runner',return_value=subprocess.CompletedProcess([],1,b'',error)):
            return u.Transport.run(d,[d.adb,'devices'])

    def test_host_daemon_error_classification_is_specific(self):
        with self.assertRaises(u.AdbServerUnavailable):self.host_error(self.dev)
        for text in ('adb.exe: cannot connect to daemon at tcp:5037: Connection refused',
                     'adb: error: cannot connect to daemon at tcp:5037: timed out'):
            self.assertTrue(u.server_unavailable(text))
        for text in ("FAILED (remote: 'cannot connect to daemon at tcp:5037')",
                     'sh: cannot connect to daemon at tcp:5037',
                     'adb: error: Permission denied', '* daemon still not running'):
            self.assertFalse(u.server_unavailable(text))
        with patch.object(self.dev,'runner',return_value=subprocess.CompletedProcess([],1,b'',b'adb: error: Permission denied')):
            with self.assertRaisesRegex(RuntimeError,'Permission denied') as caught:
                u.Transport.run(self.dev,[self.dev.adb,'devices'])
            self.assertNotIsInstance(caught.exception,u.AdbDetached)

    def test_read_recovers_when_host_service_returns_in_second_window(self):
        d=self.dev;d.wait_android();attempts=[];select=d._select
        def read(cmd,timeout):
            attempts.append(cmd)
            if len(attempts)==1:self.host_error(d)
            return b'data'
        def connection():
            if self.t<125:self.host_error(d)
            return select()
        with patch.object(d,'_guarded',side_effect=read),patch.object(d,'_select',side_effect=connection),\
                patch('builtins.input',return_value='1') as menu:
            self.assertEqual(d.query('READ_ONLY'),b'data')
        self.assertEqual(attempts,['READ_ONLY','READ_ONLY']);menu.assert_called_once()
        self.assertEqual(self.t,125);self.assertFalse(d.actions)

    def test_write_host_outage_checks_ticket_without_second_write(self):
        d=self.dev;d.os='recovery';d.id=R;d.wait_recovery();calls=[]
        def run(cmd,timeout):
            calls.append(cmd)
            if 'FAKE_WRITE' in cmd:self.host_error(d)
            if 'test -f done' in cmd:return b'0\nwritten\n'
            if cmd.startswith('rm -f'):return b''
            raise AssertionError(cmd)
        with patch.object(d,'_guarded',side_effect=run):
            self.assertEqual(d.shell('FAKE_WRITE'),b'written\n')
        self.assertEqual(sum('FAKE_WRITE' in c for c in calls),1)

    def test_host_outage_missing_write_ticket_retains_uncertainty(self):
        d=self.dev;d.wait_android();calls=[]
        def run(cmd,timeout):
            calls.append(cmd)
            if 'FAKE_FORMAT' in cmd:self.host_error(d)
            if 'test -f done' in cmd:return b'pending\n'
            raise AssertionError(cmd)
        with patch.object(d,'_guarded',side_effect=run),patch('builtins.input',return_value='0'),self.assertRaises(u.Cancelled):
            d.shell('FAKE_FORMAT')
        self.assertEqual(sum('FAKE_FORMAT' in c for c in calls),1);self.assertEqual(self.t,120)

    def test_push_host_outage_verifies_complete_file_without_resend(self):
        import hashlib
        d=self.dev;d.wait_android();source=self.root/'input.bin';source.write_bytes(b'payload');sends=[]
        def send(*args,**kwargs):sends.append(args);self.host_error(d)
        checksum=hashlib.sha256(b'payload').hexdigest().encode()+b'  /tmp/file\n'
        with patch.object(d,'_adb',side_effect=send),patch.object(d,'_restore'),patch.object(d,'query',side_effect=[b'',checksum]):
            self.assertEqual(d.adb_call('push',str(source),'/tmp/file'),b'')
        self.assertEqual(sends,[('push',str(source),'/tmp/file')])

    def test_host_outage_followed_by_changed_boot_never_replays_write(self):
        d=self.dev;d.os='recovery';d.id=R;d.wait_recovery();calls=[]
        def run(cmd,timeout):
            calls.append(cmd);d.id=A;self.host_error(d)
        with patch.object(d,'_guarded',side_effect=run),patch('builtins.input',return_value='0'),self.assertRaises(u.Cancelled):
            d.shell('FAKE_WRITE')
        self.assertEqual(len(calls),1);self.assertEqual(d.pin[-1],R);self.assertEqual(self.t,120)

    def test_bootloader_host_error_never_resends_transition(self):
        d=self.dev;d.wait_android();send=d._adb;attempts=[]
        def adb(*args,**kwargs):
            if args==('reboot','bootloader'):
                attempts.append(args);self.host_error(d)
            return send(*args,**kwargs)
        with patch.object(d,'_adb',side_effect=adb):self.assertIsNone(d.adb_call('reboot','bootloader'))
        self.assertEqual(len(attempts),1);self.assertTrue(d.last_transition_uncertain)
        self.assertEqual(d.previous_boot,A)

    def test_daemon_start_sequence_with_port_conflict_is_retryable(self):
        message='* daemon not running; starting now at tcp:5037\r\ncould not read ok from ADB Server\r\n* failed to start daemon\r\nerror: cannot connect to daemon'
        self.assertTrue(u.server_unavailable(message))
        with patch.object(self.dev,'runner',return_value=subprocess.CompletedProcess([],4294967295,b'',message.encode())):
            with self.assertRaises(u.AdbServerUnavailable):u.Transport.run(self.dev,[self.dev.adb,'devices'])
        for text in ('error: cannot connect to daemon','could not read ok from ADB Server',
                     "FAILED (remote: '* failed to start daemon')\nerror: cannot connect to daemon",'sh: error: cannot connect to daemon'):
            self.assertFalse(u.server_unavailable(text))

    def test_feature_set_wrapped_host_timeout_is_host_failure(self):
        text='* daemon still not running\nadb: error: failed to get feature set: cannot connect to daemon at tcp:5037: cannot connect to 127.0.0.1:5037: timed out (10060)'
        self.assertTrue(u.server_unavailable(text))

    def test_proven_unsent_command_can_connect_then_send_once(self):
        d=self.dev;d.os='recovery';d.id=R;d.wait_recovery();attempts=[];executed=[]
        def run(cmd,timeout):
            if 'SAFE_ACTION' in cmd:
                attempts.append(cmd)
                if len(attempts)==1:raise u.AdbNotDispatched('connect failed before request')
                executed.append(cmd);return b'OK'
            if cmd.startswith('rm -f'):return b''
            raise AssertionError(cmd)
        with patch.object(d,'_guarded',side_effect=run):self.assertEqual(d.shell('SAFE_ACTION'),b'OK')
        self.assertEqual(len(attempts),2);self.assertEqual(len(executed),1)

    def test_daemon_start_failure_after_write_checks_ticket_once(self):
        d=self.dev;d.os='recovery';d.id=R;d.wait_recovery();calls=[]
        message=b'* daemon not running; starting now at tcp:5037\ncould not read ok from ADB Server\n* failed to start daemon\nerror: cannot connect to daemon'
        def run(cmd,timeout):
            calls.append(cmd)
            if 'SYSTEM_CHUNK' in cmd:
                with patch.object(d,'runner',return_value=subprocess.CompletedProcess([],4294967295,b'',message)):
                    return u.Transport.run(d,[d.adb,'exec-out'])
            if 'test -f done' in cmd:return b'0\nchunk-complete\n'
            if cmd.startswith('rm -f'):return b''
            raise AssertionError(cmd)
        with patch.object(d,'_guarded',side_effect=run):self.assertEqual(d.shell('SYSTEM_CHUNK'),b'chunk-complete\n')
        self.assertEqual(sum('SYSTEM_CHUNK' in c for c in calls),1)
