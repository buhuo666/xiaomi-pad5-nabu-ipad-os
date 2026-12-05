"""Exercise the screenshot's identity failure boundary, with no physical device."""
import base64, io, json, shlex, shutil, struct, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'installer'),str(ROOT/'tools')]
from core import save,sha
import board_firmware as board
import identity, main
import recovery_choice
class BoardInputTests(unittest.TestCase):
    def test_r1_partial_session_can_finish_identity_without_any_vendor_firmware(self):
        class Target:
            serial='test-unit'
            recovery=False;pin=('test-unit','hw','_a','soc',False,'boot')
            def __init__(self):self.calls=[]
            def shell(self,cmd,**kwargs):
                self.calls.append(cmd)
                if cmd.startswith('set -o pipefail; command -v base64'):
                    inner=shlex.split(cmd[cmd.index('sh -c '):])[2]
                    return base64.encodebytes(self.shell(inner,**kwargs)).replace(b'\n',b'\r\n')
                if cmd==identity.WIFI_STATE:return b'Wifi is disabled\nNABU_RADIO_RC=0\n'
                if cmd==identity.BT_STATE:return b' state: OFF\nNABU_RADIO_RC=0\n'
                if cmd.startswith('test -f /mnt/vendor/persist/wlan/'):return b'yes\n'
                if cmd=='cat /mnt/vendor/persist/wlan/wlan_mac.bin':return b'wlan0=001122334455\n'
                if cmd=='cat /mnt/vendor/persist/bluetooth/.bt_nv.bin':return bytes.fromhex('001122334456')
                if cmd=='cat /sys/devices/soc0/soc_id':return b'339'
                if cmd=='cat /sys/devices/soc0/serial_number':return b'113'
                if cmd.startswith('cat /sys/class/rtc/rtc0/since_epoch;'):return b'100\n205\n100\n'
                if any(cmd=='blockdev --getsize64 /dev/block/by-name/'+v for v in ('modemst1','modemst2','fsg','fsc')):return b'4096'
                if any(cmd=='dd if=/dev/block/by-name/'+v+' bs=1048576 2>/dev/null' for v in ('modemst1','modemst2','fsg','fsc')):return bytes(4096)
                raise AssertionError('Unexpected collection: '+cmd)
        work=ROOT.parent/'installer-validation';work.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            root=Path(tmp);out=root/'target-inputs/personalized';out.mkdir(parents=True);key=bytes(range(16));(out/'image4-nonce-key.bin').write_bytes(key)
            # r1 could leave a partial GPU folder and copied reference firmware. r2 must ignore both.
            (out/'gpu').mkdir();(out/'gpu/a640_zap.mdt').write_bytes(b'stale/incomplete')
            shutil.copytree(ROOT/'firmware',root/'firmware');shutil.copytree(ROOT/'tools',root/'tools')
            d=Target();save(root/'device/target/inventory.json',dict(device_serial_sha256=sha(d.serial.encode()),soc_identity=dict(soc_id=339,serial_number=113),properties={'ro.product.device':'nabu'},ram_gib=6));save(root/'device/target-info.json',{})
            real=subprocess.run
            def local_run(cmd,**kw):return real([sys.executable,*cmd[1:]],**kw)
            save(root/'configs/firmware.json',dict(product='iPad7,11'))
            with patch('identity.subprocess.run',side_effect=local_run):x=identity.prepare(d,root)
            self.assertEqual(x['target_vendor_firmware_reads'],0);self.assertTrue(identity.verify(d,root)['bluetooth_matches'])
            self.assertEqual((out/'image4-nonce-key.bin').read_bytes(),key);self.assertFalse((out/'persist-wlan.bin').exists());self.assertFalse((out/'wireless-original').exists())
            self.assertEqual((out/'bluetooth/address-hci.bin').read_bytes(),bytes.fromhex('564433221100'));self.assertEqual(len(json.loads((out/'rmtfs/snapshot.json').read_bytes())['files']),4)
            self.assertFalse(any('firmware/' in c or 'firmware_mnt/' in c or 'bt_firmware/' in c for c in d.calls))

    def test_damaged_package_stops_before_radio_shutdown_or_any_device_read(self):
        work=ROOT.parent/'installer-validation';work.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            root=Path(tmp);shutil.copytree(ROOT/'firmware',root/'firmware')
            for rel in ('adreno640/a640_zap.mdt','nabu-wireless/crnv32.bin','nabu-wireless/bd_k82c.bin','nabu-wireless/modem.b02'):
                with self.subTest(rel=rel):
                    p=root/'firmware'/rel;b=p.read_bytes();p.write_bytes(bytes([b[0]^1])+b[1:])
                    with self.assertRaisesRegex(RuntimeError,'包内板级固件'):identity.prepare(object(),root)
                    p.write_bytes(b)
    def test_packaged_modem_matches_existing_segment_preparer_byte_for_byte(self):
        work=ROOT.parent/'installer-validation';work.mkdir(exist_ok=True);firm=board.verified_board(ROOT)
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            out=Path(tmp)/'reference';subprocess.run([sys.executable,'-B',str(ROOT/'tools/prepare_nabu_modem_firmware.py'),'--firmware',str(firm),'--output',str(out)],check=True,stdout=subprocess.DEVNULL)
            md=json.loads((out/'firmware.json').read_bytes());want={'metadata':(out/md['metadata']).read_bytes()}
            want.update({f"segment-{x['index']:02}":(out/x['file']).read_bytes() for x in md['segments'] if x['file']})
            self.assertEqual(board.modem_resources(firm),want)

    def test_exact_unknown_missing_and_explicit_temporary_recovery(self):
        from os import link
        work=ROOT.parent/'installer-validation';work.mkdir(exist_ok=True)
        for release,available,want,mode in [('12.1',['11','12','15'],12,'matched'),('16',['12','15','11'],15,'highest-available'),('preview',['11','14'],14,'highest-available'),('12',['11','15'],15,'highest-available')]:
            with self.subTest(release=release,available=available),tempfile.TemporaryDirectory(dir=work) as tmp:
                root=Path(tmp);cfg=json.loads((ROOT/'configs/recovery-profiles.json').read_bytes());save(root/'configs/recovery-profiles.json',cfg)
                for k in available:
                    p=root/cfg[k];p.parent.mkdir(parents=True,exist_ok=True);link(ROOT/cfg[k],p)
                self.assertEqual(recovery_choice.select(root,release).resolve(),(root/cfg[str(want)]).resolve())
                actual=json.loads((root/'recovery-selection.json').read_bytes());self.assertEqual((actual['mode'],actual['temporary'],actual['boot_method']),(mode,True,'fastboot boot'))
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            root=Path(tmp);img=root/'custom.img';img.write_bytes(b'explicit fixture')
            self.assertEqual(recovery_choice.select(root,'16',img),img)
            other=root/'changed.img';other.write_bytes(b'changed');self.assertRaises(RuntimeError,recovery_choice.select,root,'16',other)

    def test_missing_or_corrupt_recovery_stops(self):
        work=ROOT.parent/'installer-validation';work.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            root=Path(tmp);cfg=json.loads((ROOT/'configs/recovery-profiles.json').read_bytes());save(root/'configs/recovery-profiles.json',cfg)
            self.assertRaisesRegex(RuntimeError,'没有可用',recovery_choice.select,root,'16')
            img=root/cfg['15'];img.parent.mkdir(parents=True);img.write_bytes(b'broken')
            self.assertRaisesRegex(RuntimeError,'校验失败',recovery_choice.select,root,'16')
            self.assertFalse((root/'recovery-selection.json').exists())
