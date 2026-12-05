#!/usr/bin/env python3
"""Trigger the installed ATC sampler and fetch its first diagnostic capture."""
import argparse
import json
from pathlib import Path
import plistlib
import struct
import time
import uuid

from probe_apple_mobile_device import list_mux_devices
from probe_nabu_lockdown_session import mux_connect,exchange,tls_context,wrap_pinned
from probe_nabu_system_services import afc_read
from install_nabu_test_app import AFC

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    device,=[d for d in list_mux_devices()['response']['DeviceList'] if d['Properties']['ConnectionType']=='USB']
    record=plistlib.loads((Path('C:/ProgramData/Apple/Lockdown')/(device['Properties']['SerialNumber']+'.plist')).read_bytes())
    connection=mux_connect(device['DeviceID'],62078)
    exchange(connection,dict(Request='StartSession',HostID=record['HostID'],SystemBUID=record['SystemBUID']))
    context=tls_context(record)
    connection=wrap_pinned(context,connection,record)
    atc=exchange(connection,dict(Request='StartService',Service='com.apple.atc'))
    service=exchange(connection,dict(Request='StartService',Service='com.apple.afc'))
    stream=mux_connect(device['DeviceID'],service['Port'])
    try:
        if service.get('EnableServiceSSL'):stream=wrap_pinned(context,stream,record)
        afc=AFC(stream)
        try:previous=afc_read(afc,'/nabu-atc-stack.txt')
        except RuntimeError as error:
            if str(error)!='AFC status 8':raise
            previous=b''
        handle=afc.command(0x0d,struct.pack('<Q',3)+b'/nabu-atc-stack.request\0')
        try:afc.command(0x10,handle,uuid.uuid4().hex.encode())
        finally:afc.command(0x14,handle)
        print('ATC sampler requested',flush=True)
        time.sleep(12)
        data=afc_read(afc,'/nabu-atc-stack.txt')
        fresh=data[len(previous):] if data.startswith(previous) else data
        (args.output/'atc-stack-raw.txt').write_bytes(data)
        (args.output/'atc-stack.txt').write_bytes(fresh)
        result=dict(atc_start_service=atc,stack_bytes=len(fresh),previous_bytes=len(previous),
                    complete=b'NABU LOCKSTACK: COMPLETE' in fresh,
                    read_only_target_observation=True,control_request_written=True)
        (args.output/'result.json').write_text(json.dumps(result,indent=2)+'\n')
        print(json.dumps(result),flush=True)
        if not result['complete']:raise SystemExit(1)
    finally:
        stream.close()
        connection.close()

if __name__=='__main__':main()
