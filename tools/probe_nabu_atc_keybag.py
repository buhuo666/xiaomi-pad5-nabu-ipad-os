#!/usr/bin/env python3
"""Read the scoped ATC Keybag diagnostic over the existing paired AFC session."""
import argparse
import json
from pathlib import Path
import plistlib
import time

from probe_apple_mobile_device import list_mux_devices,utc_now
from probe_nabu_lockdown_session import mux_connect,exchange,tls_context,wrap_pinned
from probe_nabu_system_services import afc_read
from install_nabu_test_app import AFC


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--wait',type=float,default=45)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    device,=[d for d in list_mux_devices()['response']['DeviceList'] if d['Properties']['ConnectionType']=='USB']
    record=plistlib.loads((Path('C:/ProgramData/Apple/Lockdown')/(device['Properties']['SerialNumber']+'.plist')).read_bytes())
    control=mux_connect(device['DeviceID'],62078)
    session=exchange(control,dict(Request='StartSession',HostID=record['HostID'],SystemBUID=record['SystemBUID']))
    context=tls_context(record)
    control=wrap_pinned(context,control,record)
    stream=None
    report=dict(started_utc=utc_now(),read_only=True,authorization_verified=False)
    data=b''
    try:
        exchange(control,dict(Request='StartService',Service='com.apple.atc'))
        service=exchange(control,dict(Request='StartService',Service='com.apple.afc'))
        stream=mux_connect(device['DeviceID'],service['Port'])
        if service.get('EnableServiceSSL'):stream=wrap_pinned(context,stream,record)
        afc=AFC(stream)
        deadline=time.monotonic()+args.wait
        while True:
            try:
                data=afc_read(afc,'/nabu-atc-keybag.txt')
                if b'hook=' in data or b'runtime_symbols=missing' in data:break
            except RuntimeError as error:
                if str(error)!='AFC status 8':raise
            if time.monotonic()>=deadline:break
            time.sleep(1)
        (args.output/'atc-keybag.txt').write_bytes(data)
        text=data.decode('utf-8',errors='replace')
        report.update(bytes=len(data),hook_installed='hook=installed ' in text,
                      keybag_present='keybag_present=1' in text,
                      prepare_enter_count=text.count('prepare_enter '),prepare_exit_count=text.count('prepare_exit '))
        print(text)
        exchange(control,dict(Request='StopSession',SessionID=session['SessionID']))
    finally:
        if stream:stream.close()
        control.close()
        report['finished_utc']=utc_now()
        (args.output/'result.json').write_text(json.dumps(report,indent=2)+'\n')
        print(json.dumps(report))


if __name__=='__main__':main()
