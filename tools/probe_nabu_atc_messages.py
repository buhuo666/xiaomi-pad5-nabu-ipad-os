#!/usr/bin/env python3
"""Observe initial ATC messages over a pinned session without requesting a sync.

The installed idm_sync.dll uses a little-endian 32-bit frame length for ATC
(its 0x180004c20/0x180004e50 helpers, endian argument zero).
Only message names and structural metadata are reported; no signing data.
"""
import argparse
import json
from pathlib import Path
import plistlib
import socket
import struct
import time

from probe_apple_mobile_device import list_mux_devices, utc_now
from probe_nabu_lockdown_session import mux_connect, exchange, tls_context, wrap_pinned, receive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seconds', type=float, default=35)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    report = dict(started_utc=utc_now(), observation_seconds=args.seconds, messages=[],
                  sync_requested=False, authorization_verified=False)
    device, = [d for d in list_mux_devices()['response']['DeviceList']
               if d['Properties']['ConnectionType'] == 'USB']
    record = plistlib.loads((Path('C:/ProgramData/Apple/Lockdown') /
                            (device['Properties']['SerialNumber'] + '.plist')).read_bytes())
    connection = mux_connect(device['DeviceID'], 62078)
    start = exchange(connection, dict(Request='StartSession', HostID=record['HostID'],
                                     SystemBUID=record['SystemBUID']))
    context = tls_context(record)
    connection = wrap_pinned(context, connection, record)
    stream = None
    try:
        reply = exchange(connection, dict(Request='StartService', Service='com.apple.atc'))
        stream = mux_connect(device['DeviceID'], reply['Port'])
        if reply.get('EnableServiceSSL'):
            stream = wrap_pinned(context, stream, record)
        report['service_tls_connected'] = True
        began = time.monotonic()
        deadline = began + args.seconds
        while time.monotonic() < deadline:
            stream.settimeout(deadline - time.monotonic())
            try:
                header = receive(stream, 4)
                size, = struct.unpack('<I', header)
                payload = receive(stream, size)
            except socket.timeout:
                report['observation_deadline_reached'] = True
                break
            message = plistlib.loads(payload)
            row = dict(seconds=round(time.monotonic() - began, 3), bytes=size,
                       keys=sorted(message), command=message.get('Command'),
                       name=message.get('Name'))
            report['messages'].append(row)
            print(json.dumps(row), flush=True)
        report['elapsed_seconds'] = round(time.monotonic() - began, 3)
        report['sync_allowed_observed'] = any(
            row['command'] == 'SyncAllowed' or row['name'] == 'SyncAllowed'
            for row in report['messages'])
        exchange(connection, dict(Request='StopSession', SessionID=start['SessionID']))
    except Exception as error:
        report['error'] = type(error).__name__ + ': ' + str(error)
    finally:
        if stream:
            stream.close()
        connection.close()
        report['finished_utc'] = utc_now()
        (args.output / 'messages.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    main()
