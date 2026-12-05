#!/usr/bin/env python3
"""Build the software AES service against the exported 8796 headers."""
import argparse
import json
import shutil
from pathlib import Path
import subprocess
import sys
import tarfile
from check_darwinboot_8796 import host_command, host_path

ROOT=Path(__file__).resolve().parents[1]


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--data-build',type=Path,required=True)
    ap.add_argument('--output',type=Path,required=True)
    ap.add_argument('--aes-only',action='store_true',help='Build only NabuAES.o for a candidate that reuses the qualified remaining object set')
    ap.add_argument('--usb-only',action='store_true',help='Build only the native USB transport object; reuse all other qualified objects')
    ap.add_argument('--compiler',default='clang++' if sys.platform=='darwin' else 'clang++-18')
    ap.add_argument('--power',action='store_true',help='Include the Pad 5 PMIC, battery and RTC service')
    ap.add_argument('--usb',action='store_true',help='Include the DWC3 CDC runtime-log channel')
    ap.add_argument('--usb-reference',action='store_true',help='Compile the recovered stock controller ABI reference (not linked)')
    ap.add_argument('--native-usb',action='store_true',help='Include the stock USB family adapter and DWC3 bidirectional transport')
    ap.add_argument('--wireless',action='store_true',help='Include the Nabu SM8150 wireless foundation')
    ap.add_argument('--ath10k',action='store_true',help='Use the cold-boot ath10k platform bridge; link its separately built object too')
    ap.add_argument('--station-header',type=Path,default=ROOT/'build/xnu8796-reference/tree/bsd/sys/hakios.sta.h',
                    help='Station ABI header from the patched kernel source tree')
    ap.add_argument('--gpu',action='store_true',help='Start the separately built A640 backend when nabu-gpu=1 is selected')
    ap.add_argument('--return-trace',action='store_true',help='Include first-loader-return diagnostic objects for the separate offline patch step')
    a=ap.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    assert not a.native_usb or a.power, 'Native USB reconnect uses the PMIC power sampler'
    assert not a.ath10k or a.wireless, 'ath10k requires the Nabu wireless owners'
    headers=ROOT/'build/nabu-kernel-headers-v29'
    if not headers.exists():
        headers.mkdir()
        with tarfile.open(a.data_build/'kernel-headers.tar.gz') as archive:
            archive.extractall(headers,filter='data')
    flags=[a.compiler,'-target','arm64-apple-ios16.5','-std=gnu++17','-Os','-g','-fstack-usage',
        '-mkernel','-fapple-kext','-fno-exceptions','-fno-rtti','-fno-builtin','-fno-stack-protector','-fno-use-cxa-atexit',
        '-fno-unwind-tables','-fno-asynchronous-unwind-tables','-fno-c++-static-destructors','-nostdinc','-nostdinc++',
        '-DKERNEL=1','-D__DARWIN_64_BIT_INO_T=1','-DARM64_BOARD_CONFIG_BCM2837','-DXNU_TARGET_OS_IOS=1',
        '-Wno-deprecated-declarations','-Wno-inconsistent-missing-override']
    include=[a.data_build/'include',ROOT/'src/NativeAES',ROOT/'patches/nabu-storage',
        headers/'EXTERNAL_HEADERS',headers/'sdk-kernel']
    include += [headers/'EXPORT_HDRS'/directory for directory in ('osfmk','bsd','libkern','pexpert','iokit','security')]
    if a.ath10k:
        abi_include=a.output/'station-include'
        (abi_include/'sys').mkdir(parents=True,exist_ok=True)
        shutil.copyfile(a.station_header,abi_include/'sys/hakios.sta.h')
        if '#include <sys/hakios.security.h>' in a.station_header.read_text():
            shutil.copyfile(a.station_header.with_name('hakios.security.h'),abi_include/'sys/hakios.security.h')
        include.insert(0,abi_include)
        include.append(ROOT/'src/hakios-8796/xnu/files/bsd')
    flags += ['-I'+host_path(p) for p in include]
    if a.power: flags += ['-DNABU_POWER_SERVICE=1']
    if a.usb or a.native_usb: flags += ['-DNABU_USB_SERVICE=1']
    if a.native_usb: flags += ['-DNABU_USB_NATIVE_SERVICE=1']
    if a.wireless: flags += ['-DNABU_WIRELESS_SERVICE=1']
    if a.ath10k: flags += ['-DNABU_ATH10K_SERVICE=1']
    if a.gpu: flags += ['-DNABU_GPU_SERVICE=1']
    sources = [('NabuAES',ROOT/'patches/nabu-apfs/NabuAES.cpp'),
                        ('NabuDataBlock',ROOT/'patches/nabu-storage/NabuDataBlock.cpp'),
                        ('AESReference',ROOT/'patches/nabu-apfs/AESReference.cpp'),
                        ('NabuDataKmod',ROOT/'patches/nabu-storage/NabuDataKmod.cpp')]
    if a.power: sources.append(('NabuPower',ROOT/'patches/nabu-power/NabuPower.cpp'))
    if a.usb or a.native_usb: sources.append(('NabuUsbCaptureCdc',ROOT/'patches/nabu-usb/NabuUsbCaptureCdc.cpp'))
    if a.native_usb: sources.append(('NabuUsbNativeController',ROOT/'patches/nabu-usb/NabuUsbNativeController.cpp'))
    if a.usb_reference or a.native_usb: sources.append(('NativeUsbReference',ROOT/'patches/nabu-usb/NativeUsbReference.cpp'))
    if a.wireless:
        sources.append(('NabuWireless',ROOT/'patches/nabu-wireless/NabuWireless.cpp'))
        sources.append(('NabuBluetooth',ROOT/'patches/nabu-wireless/NabuBluetooth.cpp'))
        sources.append(('NabuModem',ROOT/'patches/nabu-wireless/NabuModem.cpp'))
        sources.append(('NabuAdsp',ROOT/'patches/nabu-audio/NabuAdsp.cpp'))
        sources.append(('NabuGlink',ROOT/'patches/nabu-wireless/NabuGlink.cpp'))
        sources.append(('NabuRmtfs',ROOT/'patches/nabu-wireless/NabuRmtfs.cpp'))
        sources.append(('NabuMsa',ROOT/'patches/nabu-wireless/NabuMsa.cpp'))
        runtime=('NabuAth10kRuntime','NabuAth10kQrtr') if a.ath10k else ('NabuWlanRuntime',)
        for name in ('NabuWlanDma','NabuWlanController',*runtime):
            sources.append((name,ROOT/'patches/nabu-wireless'/(name+'.cpp')))
        if a.ath10k:
            sources.append(('NabuWlanService',ROOT/'patches/nabu-wireless/NabuWlanService.cpp'))
        for name in ('ArmSmmu4K','ArmSmmu4KContext','ArmSmmu4KProgram','ArmSmmu4KStreams'):
            sources.append((name,ROOT/'src/ArmSmmu4K-nabu'/(name+'.c')))
    if a.return_trace:
        sources.append(('NabuReturnTrace',ROOT/'patches/nabu-diagnostics/NabuReturnTrace.cpp'))
        sources.append(('NabuReturnTraceAsm',ROOT/'patches/nabu-diagnostics/NabuReturnTrace.S'))
    if a.aes_only:sources=[item for item in sources if item[0]=='NabuAES']
    if a.usb_only:
        assert a.native_usb and not a.aes_only
        sources=[item for item in sources if item[0]=='NabuUsbCaptureCdc']
    for name,source in sources:
        source_flags=flags
        if source.suffix=='.c':
            cxx_only={'-std=gnu++17','-fapple-kext','-fno-exceptions','-fno-rtti','-fno-use-cxa-atexit',
                '-fno-c++-static-destructors','-nostdinc++','-Wno-inconsistent-missing-override'}
            source_flags=[a.compiler.replace('clang++','clang'),'-std=c11']+[flag for flag in flags[1:] if flag not in cxx_only]
        subprocess.run(host_command(source_flags+['-c',host_path(source),'-o',host_path(a.output/(name+'.o'))]),check=True)
    (a.output/'compile-command.json').write_text(json.dumps(flags,indent=2)+'\n')


if __name__=='__main__':main()
