"""Exercise real localhost socket framing and failures without any USB device."""
from pathlib import Path
import socket,struct,threading,tempfile,unittest
from unittest.mock import patch
import adb_socket as a,usb_link as u

class AdbSocketTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.errors=[];self.threads=[]
    def tearDown(self):
        for thread in self.threads:thread.join(4)
        self.assertFalse(any(t.is_alive() for t in self.threads),'fixture server did not stop')
        self.assertFalse(self.errors,self.errors)
    def server(self,handler):
        listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen(1);listener.settimeout(3)
        def work():
            try:
                with listener:
                    s,_=listener.accept()
                    with s:s.settimeout(3);handler(s)
            except BaseException as e:self.errors.append(e)
        th=threading.Thread(target=work);th.start();self.threads.append(th)
        return a.Client('adb',self.root,listener.getsockname())
    def request(self,s):return a.Client.exact(s,int(a.Client.exact(s,4),16)).decode()
    def selected(self,s):self.assertEqual(self.request(s),'host:transport:serial');s.sendall(b'OKAY')
    def test_host_reply_can_arrive_in_small_parts(self):
        def actual(s):
            self.assertEqual(self.request(s),'host:devices');body=b'serial\trecovery\n'
            for b in b'OKAY'+f'{len(body):04x}'.encode()+body:s.sendall(bytes([b]))
        c=self.server(actual);self.assertEqual(c.run(['devices'],2),b'List of devices attached\nserial\trecovery\n\n')
    def test_timeout_before_connect_never_starts_another_server(self):
        c=a.Client('adb',self.root,connector=lambda *a,**k:(_ for _ in ()).throw(TimeoutError('10060')))
        with patch.object(c,'start_once') as start,self.assertRaises(u.AdbNotDispatched):c.execute('serial','WRITE',1)
        start.assert_not_called()
    def test_closed_transport_selection_is_unsent(self):
        requests=[]
        c=self.server(lambda s:requests.append(self.request(s)))
        with self.assertRaises(u.AdbNotDispatched):c.execute('serial','WRITE',2)
        self.assertEqual(requests,['host:transport:serial'])
    def test_execute_preserves_binary_output(self):
        def handler(s):
            self.selected(s);self.assertEqual(self.request(s),'exec:READ');s.sendall(b'OKAY\x00\xff\x01test\n')
        c=self.server(handler);self.assertEqual(c.execute('serial','READ',2),b'\x00\xff\x01test\n')
    def test_after_exec_send_no_reply_is_unknown_not_unsent(self):
        seen=[]
        def handler(s):self.selected(s);seen.append(self.request(s))
        c=self.server(handler)
        with self.assertRaises(u.RecoveryReplyLost) as got:c.execute('serial','WRITE',2)
        self.assertNotIsInstance(got.exception,u.AdbNotDispatched);self.assertEqual(seen,['exec:WRITE'])
    def test_explicit_transport_rejection_is_unsent(self):
        def handler(s):
            self.request(s);msg=b'device not found';s.sendall(b'FAIL'+f'{len(msg):04x}'.encode()+msg)
        c=self.server(handler)
        with self.assertRaises(u.AdbNotDispatched):c.execute('serial','WRITE',2)
    def test_sync_frames_and_contents(self):
        data=bytes(range(256))*600;src=self.root/'input.bin';src.write_bytes(data);received=bytearray()
        def handler(s):
            self.selected(s);self.assertEqual(self.request(s),'sync:');s.sendall(b'OKAY')
            self.assertEqual(a.Client.exact(s,4),b'SEND');n=struct.unpack('<I',a.Client.exact(s,4))[0]
            self.assertEqual(a.Client.exact(s,n),b'/tmp/file,33206')
            while True:
                tag=a.Client.exact(s,4);n=struct.unpack('<I',a.Client.exact(s,4))[0]
                if tag==b'DONE':break
                self.assertEqual(tag,b'DATA');self.assertLessEqual(n,65536);received.extend(a.Client.exact(s,n))
            s.sendall(b'OKAY'+bytes(4))
        c=self.server(handler);self.assertEqual(c.push('serial',src,'/tmp/file',3),b'');self.assertEqual(received,data)
    def test_sync_loss_after_send_cannot_be_replayed(self):
        src=self.root/'input.bin';src.write_bytes(b'content')
        def handler(s):
            self.selected(s);self.assertEqual(self.request(s),'sync:');s.sendall(b'OKAY');self.assertEqual(a.Client.exact(s,4),b'SEND')
        c=self.server(handler)
        with self.assertRaises(u.RecoveryReplyLost) as got:c.push('serial',src,'/tmp/file',3)
        self.assertNotIsInstance(got.exception,u.AdbNotDispatched)
    def test_sync_explicit_file_failure_is_not_a_connection_retry(self):
        src=self.root/'input.bin';src.write_bytes(b'')
        def handler(s):
            self.selected(s);self.request(s);s.sendall(b'OKAY');self.assertEqual(a.Client.exact(s,4),b'SEND')
            n=struct.unpack('<I',a.Client.exact(s,4))[0];a.Client.exact(s,n);a.Client.exact(s,8)
            msg=b'permission denied';s.sendall(b'FAIL'+struct.pack('<I',len(msg))+msg)
        c=self.server(handler)
        with self.assertRaisesRegex(RuntimeError,'permission denied') as got:c.push('serial',src,'/tmp/file',3)
        self.assertNotIsInstance(got.exception,u.AdbDetached)
    def test_stdin_protocol_closes_input_without_closing_reply_stream(self):
        def handler(s):
            self.selected(s);self.assertEqual(self.request(s),'shell,v2,raw:INPUT');s.sendall(b'OKAY')
            self.assertEqual(a.Client.exact(s,5),b'\x00'+struct.pack('<I',5));self.assertEqual(a.Client.exact(s,5),b'hello')
            self.assertEqual(a.Client.exact(s,5),b'\x04'+bytes(4))
            s.sendall(b'\x01'+struct.pack('<I',8)+b'received'+b'\x03'+struct.pack('<I',1)+b'\x00')
        c=self.server(handler);self.assertEqual(c.execute('serial','INPUT',3,b'hello'),b'received')

    def test_environment_path_is_detected_without_fixed_drive(self):
        with patch.object(a.shutil,'which',return_value=str(self.root/'sdk/adb.exe')):
            self.assertEqual(a.environment_adb(),str((self.root/'sdk/adb.exe').resolve()))
        self.assertEqual(a.startup_candidates('X:/SDK/adb.exe','Y:/bundle/adb.exe'),['X:/SDK/adb.exe','Y:/bundle/adb.exe'])
        self.assertEqual(a.startup_candidates(None,'Y:/bundle/adb.exe'),['Y:/bundle/adb.exe'])
        self.assertEqual(a.startup_candidates('X:/SDK/adb.exe','X:/SDK/adb.exe'),['X:/SDK/adb.exe'])

    def test_working_server_does_not_launch_either_binary(self):
        def handler(s):self.assertEqual(self.request(s),'host:version');s.sendall(b'OKAY00040029')
        c=self.server(handler)
        with patch.object(c,'start_once') as start:self.assertEqual(c.host('host:version',2),b'0029')
        start.assert_not_called()

    @unittest.skipUnless(a.os.name=='nt','Windows startup coordination')
    def test_failed_environment_start_falls_back_once_to_bundle(self):
        from unittest.mock import Mock,MagicMock
        c=a.Client('bundle-adb',self.root);c.environment='environment-adb'
        kernel=Mock();kernel.CreateMutexW.return_value=123;kernel.WaitForSingleObject.return_value=0
        ready=MagicMock();c.connector=Mock(side_effect=[ConnectionRefusedError(),ConnectionRefusedError(),ready])
        failed=Mock(returncode=9);failed.poll.return_value=9;ok=Mock()
        with patch.object(a.ctypes,'WinDLL',return_value=kernel),patch.object(a.subprocess,'Popen',side_effect=[failed,ok]) as spawn:
            c.start_once()
        self.assertEqual([v.args[0][0] for v in spawn.call_args_list],['environment-adb','bundle-adb'])
        self.assertTrue(all(v.args[0][-2:]==['server','nodaemon'] for v in spawn.call_args_list))
        failed.kill.assert_not_called();ok.kill.assert_not_called()

    @unittest.skipUnless(a.os.name=='nt','Windows startup coordination')
    def test_slow_environment_start_is_never_killed_or_duplicated(self):
        from unittest.mock import Mock
        c=a.Client('bundle-adb',self.root);c.environment='environment-adb'
        kernel=Mock();kernel.CreateMutexW.return_value=123;kernel.WaitForSingleObject.return_value=0
        c.connector=Mock(side_effect=[ConnectionRefusedError(),TimeoutError()]);child=Mock();child.poll.return_value=None
        with patch.object(a.ctypes,'WinDLL',return_value=kernel),patch.object(a.subprocess,'Popen',return_value=child) as spawn,\
             patch.object(a.time,'monotonic',side_effect=[0,1,46]),patch.object(a.time,'sleep'):
            with self.assertRaisesRegex(u.AdbNotDispatched,'仍在启动'):c.start_once()
        spawn.assert_called_once();child.kill.assert_not_called();child.terminate.assert_not_called()
