"""Reproduce CRLF root shells, exact binary reads and non-replayed action receipts."""
from pathlib import Path
from unittest.mock import patch
import base64,contextlib,io,re,shlex,subprocess,tempfile,unittest
import usb_link as u,recovery_checks as rc,identity,deploy,main
from core import Journal,save,load,sha

BOOT='11111111-1111-4111-8111-111111111111'

class RootShell(u.Transport):
    """Model root-shell ONLCR after executing a read, including the protocol trailer."""
    def __init__(self,root,crlf=True,recovery=False,reader=None):
        super().__init__(root,'fixture',runner=lambda *a,**k:None)
        self.crlf=crlf;self.recovery=recovery;self.reader=reader;self.calls=[];self.rc=0
    def run(self,args,timeout=120,**kw):
        if args[-1]=='devices':return b'List of devices attached\nfixture\tdevice\n'
        raise AssertionError(args)
    def _adb(self,*args,timeout=120):
        self.calls.append(args)
        if args[0]=='shell':
            raw=b'TWRP\n\nNABU_MODE\n' if self.recovery else b'\n1\nNABU_MODE\n'
        else:
            self.assert_exec(args)
            outer=shlex.split(args[1])[2]
            quoted=shlex.split(outer)[2];assert quoted.endswith(';')
            cmd=quoted[:-1];token=re.search(r'NABU_RC_[0-9a-f]{32}',outer)[0]
            if cmd.startswith('if [ "$(cat /proc/sys/kernel/random/boot_id)"'):
                cmd=cmd.split(' fi; ',1)[1]
            if cmd==u.PIN_CMD:
                body=('nabu\nhardware\n\n_a\n'+('TWRP\n\n' if self.recovery else '\n1\n')+'0\n339\n'+BOOT+'\n').encode()
            else:
                encoded=' | base64' in cmd
                if encoded:
                    self.assert_pipe(cmd)
                    cmd=shlex.split(cmd[cmd.index('sh -c '):])[2]
                if self.reader is None:raise AssertionError(cmd)
                body=self.reader(cmd)
                if encoded:body=base64.encodebytes(body)
            raw=body+b'\n'+token.encode()+b':'+str(self.rc).encode()+b'\n'
        return raw.replace(b'\n',b'\r\n') if self.crlf else raw
    @staticmethod
    def assert_exec(args):assert args[0]=='exec-out' and args[1].startswith(('su -c ','sh -c '))
    @staticmethod
    def assert_pipe(cmd):assert 'set -o pipefail' in cmd and 'command -v base64' in cmd

class AdbByteTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
    def test_trailer_accepts_lf_crlf_without_changing_payload_bytes(self):
        token='NABU_RC_test'
        for body in (b'',b'0\n',b'\x00\xff\r',b'\r\n',bytes(range(256))):
            for ending in (b'\n',b'\r\n'):
                raw=body+ending+token.encode()+b':0'+ending
                self.assertEqual(rc.shell_result(raw,token),body)
    def test_exact_report_reply_returns_one_identity_line(self):
        self.assertEqual(rc.shell_result(b'0\r\n\r\nNABU_RC_DEBUG:0\r\n','NABU_RC_DEBUG','Android'),b'0\r\n')
    def test_remote_failures_and_truncated_trailers_still_fail(self):
        for ending in (b'\n',b'\r\n'):
            with self.assertRaisesRegex(u.RemoteCommandError,'71.*denied'):
                rc.shell_result(b'denied'+ending+b'TAG:71'+ending,'TAG','Android')
        for raw in (b'',b'\nTAG:0',b'\nTAG:0\r',b'\nTAG:0\r\n',b'\nTAG:0\nnoise',b'\nTAG:9999\n',b'\nOTHER:0\n'):
            with self.assertRaises(u.RecoveryReplyLost):rc.shell_result(raw,'TAG')
    def test_three_consecutive_android_and_recovery_bindings_with_crlf(self):
        for recovery in (False,True):
            for crlf in (False,True):
                d=RootShell(self.root,crlf,recovery)
                for _ in range(3):self.assertEqual(d._bind(),BOOT)
                self.assertEqual(d.reconnections,0)
    def test_report_139264_bytes_are_restored_without_stripping_original_crlf(self):
        data=bytearray(139264)
        for i in range(8):data[100+i*17]=10
        data[99]=13;data[-1]=13;data=bytes(data)
        d=RootShell(self.root,reader=lambda c:data)
        self.assertEqual(len(d._shell('dd if=/dev/block/sda')),139272)
        self.assertEqual(d.read('/dev/block/sda',0,len(data)),data)
    def test_all_byte_values_exact_for_both_environments_and_maximum_block(self):
        for recovery in (False,True):
            for size in (4096,16*1024**2):
                data=bytes(range(256))*(size//256)
                d=RootShell(self.root,recovery=recovery,reader=lambda c:data)
                self.assertEqual(d.read('/dev/block/sda36',4096,size),data)
                self.assertEqual(d.reconnections,0)
    def test_binary_read_rejects_invalid_noncanonical_truncated_or_excessive_data(self):
        class D:
            def shell(self,*a,**kw):raise AssertionError('No write allowed')
            def query(self,*a,**kw):return self.raw
        d=D()
        for raw in (b'!',b'AA',b'AB==',b'AAAA',b'',b'AA==\x0b',b'AAAA====',b'AA==garbage',b'A'*5000):
            d.raw=raw
            with self.assertRaises(RuntimeError):u.binary_query(d,'READ',size=1,max_bytes=1)
        d.raw=b' \tAA==\r\n';self.assertEqual(u.binary_query(d,'READ',size=1,max_bytes=1),b'\0')
    def test_read_failure_not_hidden_by_valid_base64_and_not_replayed(self):
        d=RootShell(self.root,reader=lambda c:bytes(4096));d.rc=1
        with self.assertRaises(u.RemoteCommandError):d.read('/dev/block/sda',0,4096)
        self.assertEqual(len(d.calls),1);self.assertEqual(d.reconnections,0)
    def test_block_range_validation_occurs_before_any_request(self):
        d=RootShell(self.root)
        for path,offset,size in [('/dev/block/sda;bad',0,4096),('/dev/block/sda',1,4096),('/dev/block/sda',0,17*1024**2),('/dev/block/sda',-4096,4096)]:
            with self.assertRaises(RuntimeError):d.read(path,offset,size)
        self.assertFalse(d.calls)
    def test_real_gpt_parser_reads_both_tables_under_crlf(self):
        from test_installer import fixture
        g=fixture(unused_residue=True)
        def read(cmd):
            if cmd=='readlink -f /dev/block/by-name/userdata':return b'/dev/block/sda31\n'
            m=re.fullmatch(r'dd if=/dev/block/sda bs=4096 skip=(\d+) count=(\d+) 2>/dev/null',cmd);self.assertIsNotNone(m)
            off,n=map(int,m.groups());offset=off*4096;size=n*4096
            if offset<len(g.primary):return g.primary[offset:offset+size]
            start=g.total*4096-len(g.backup);self.assertGreaterEqual(offset,start)
            return g.backup[offset-start:offset-start+size]
        d=RootShell(self.root,reader=read)
        with patch.object(deploy,'read_number',side_effect=[4096,g.total*4096]):actual=deploy.get_gpt(d)
        self.assertEqual((actual.primary,actual.backup),(g.primary,g.backup));self.assertEqual(d.reconnections,0)
    def test_persist_bluetooth_bytes_and_rmtfs_binary_pattern_survive(self):
        wifi=b'wlan0=001122334455\n';bt=b'\x00\x0a\xff\x0d\x0a\x01';rmtfs=bytes(range(256))*16
        def read(cmd):
            if cmd.startswith('test -f '):return b'yes\n'
            if cmd.endswith('/wlan_mac.bin'):return wifi
            if cmd.endswith('/.bt_nv.bin'):return bt
            if cmd.startswith('dd if=/dev/block/by-name/modemst1'):return rmtfs
            raise AssertionError(cmd)
        d=RootShell(self.root,reader=read)
        _,w,b=identity.persist_files(d);self.assertEqual((w,b),(wifi,bt))
        self.assertEqual(u.binary_query(d,'dd if=/dev/block/by-name/modemst1 bs=1048576 2>/dev/null',size=len(rmtfs)),rmtfs)
    def test_full_readonly_scan_binds_six_gib_device_and_saves_gpt_under_crlf(self):
        from test_installer import fixture
        g=fixture()
        props={'ro.product.device':'nabu','ro.product.model':'fixture-model','ro.build.version.release':'15',
               'ro.boot.slot_suffix':'_a','ro.boot.flash.locked':'0','ro.serialno':'hardware'}
        def read(cmd):
            if cmd.startswith('getprop '):return props[cmd.split()[1]].encode()+b'\n'
            if cmd=='cat /sys/devices/soc0/soc_id':return b'339\n'
            if cmd=='cat /sys/devices/soc0/serial_number':return b'339\n'
            if cmd.startswith("grep '^MemTotal:'"):return b'MemTotal: 5242880 kB\n'
            if cmd.startswith('if test -b /dev/block/by-name/'):
                return sha(b'fixture boot partition').encode()+b'  /dev/block/by-name/boot_a\n'
            if cmd=='readlink -f /dev/block/by-name/userdata':return b'/dev/block/sda31\n'
            if cmd=='blockdev --getss /dev/block/sda':return b'4096\n'
            if cmd=='blockdev --getsize64 /dev/block/sda':return str(g.total*4096).encode()+b'\n'
            m=re.fullmatch(r'dd if=/dev/block/sda bs=4096 skip=(\d+) count=(\d+) 2>/dev/null',cmd)
            self.assertIsNotNone(m,cmd);off,n=map(int,m.groups());off*=4096;n*=4096
            if off<len(g.primary):return g.primary[off:off+n]
            tail=g.total*4096-len(g.backup);self.assertGreaterEqual(off,tail)
            return g.backup[off-tail:off-tail+n]
        d=RootShell(self.root,reader=read)
        with contextlib.redirect_stdout(io.StringIO()):result=main.scan(d,self.root)
        self.assertEqual(result['ram_gib'],6);self.assertEqual(result['hardware_serial'],'hardware')
        actual=deploy.saved_gpt(self.root,'before')
        self.assertEqual((actual.primary,actual.backup),(g.primary,g.backup));self.assertEqual(d.reconnections,0)
        self.assertFalse(result['device_writes_performed'])
    def test_crlf_saved_action_success_failure_and_pending_never_replay(self):
        from test_usb_link import Device,R
        for recovery in (False,True):
            for code in (0,71):
                d=Device(self.root)
                if recovery:d.os='recovery';d.id=R;d.wait_recovery()
                else:d.wait_android()
                sent=[];polls=[]
                def guarded(cmd,timeout):
                    if 'FAKE_ACTION' in cmd:
                        sent.append(cmd);raise u.RecoveryReplyLost('reply lost')
                    if 'test -f done' in cmd:
                        polls.append(cmd)
                        if len(polls)==1:return b'pending\r\n'
                        return str(code).encode()+b'\r\n'+(b'complete\r\n' if code==0 else b'denied\r\n')
                    if cmd.startswith('rm -f'):return b''
                    raise AssertionError(cmd)
                with patch.object(d,'_guarded',side_effect=guarded),patch('usb_link.time.sleep'),contextlib.redirect_stdout(io.StringIO()):
                    if code:
                        with self.assertRaisesRegex(u.RemoteCommandError,'71.*denied'):d.shell('FAKE_ACTION')
                    else:self.assertEqual(d.shell('FAKE_ACTION'),b'complete\r\n')
                self.assertEqual(len(sent),1);self.assertEqual(len(polls),2)
