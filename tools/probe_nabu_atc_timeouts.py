#!/usr/bin/env python3
"""Read the ATC constructor's diagnostic receipt through the paired AFC service."""
import argparse
import json
from pathlib import Path
import plistlib
import re

from probe_apple_mobile_device import list_mux_devices
from probe_nabu_lockdown_session import mux_connect, exchange, tls_context, wrap_pinned
from probe_nabu_system_services import afc_read
from install_nabu_test_app import AFC


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    device, = [d for d in list_mux_devices()['response']['DeviceList']
               if d['Properties']['ConnectionType'] == 'USB']
    record = plistlib.loads((Path('C:/ProgramData/Apple/Lockdown') /
                            (device['Properties']['SerialNumber'] + '.plist')).read_bytes())
    connection = mux_connect(device['DeviceID'], 62078)
    start = exchange(connection, dict(Request='StartSession', HostID=record['HostID'],
                                     SystemBUID=record['SystemBUID']))
    context = tls_context(record)
    connection = wrap_pinned(context, connection, record)
    try:
        exchange(connection, dict(Request='StartService', Service='com.apple.atc'))
        reply = exchange(connection, dict(Request='StartService', Service='com.apple.afc'))
        stream = mux_connect(device['DeviceID'], reply['Port'])
        if reply.get('EnableServiceSSL'):
            stream = wrap_pinned(context, stream, record)
        try:
            data = afc_read(AFC(stream), '/nabu-atc-timeouts.txt')
        finally:
            stream.close()
        (args.output / 'atc-timeouts.txt').write_bytes(data)
        text = data.decode('utf-8')
        results = [int(x) for x in re.findall(r'^image=.* result=(-?\d+) ', text, re.M)]
        result = dict(complete='located_images=2 expected=2 complete=1' in text,
                      image_results=results, patched=results == [1, 1],
                      receipt_only=True, independent_instruction_readback_required=True)
        (args.output / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
        print(text)
        print(json.dumps(result))
        exchange(connection, dict(Request='StopSession', SessionID=start['SessionID']))
    finally:
        connection.close()


if __name__ == '__main__':
    main()
