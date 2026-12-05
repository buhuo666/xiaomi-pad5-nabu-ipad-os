#!/usr/bin/env python3
"""Read iTunes capabilities over an existing pinned USB pairing; never install or pair."""
import argparse
import json
from pathlib import Path
import plistlib
import time

from probe_apple_mobile_device import list_mux_devices,utc_now
from probe_nabu_lockdown_session import mux_connect,exchange,tls_context,wrap_pinned

DOMAIN='com.apple.mobile.iTunes'
VERSION_KEY='MinMacOSVersion'  # Present in the original 20F66 Checkpoint.xml.


def shape(value):
    if isinstance(value,bytes):
        return {'type':'bytes','length':len(value)}
    if isinstance(value,str):
        return {'type':'str','length':len(value)}
    if isinstance(value,dict):
        return {key:shape(item) for key,item in value.items()}
    if isinstance(value,list):
        return {'type':'list','count':len(value)}
    return value


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--timeout',type=float,default=55,
                        help='Seconds per query; four RPCs can each wait 5 seconds in send and receive')
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    device,=[d for d in list_mux_devices()['response']['DeviceList']
             if d['Properties']['ConnectionType']=='USB']
    pairing=Path('C:/ProgramData/Apple/Lockdown')/(device['Properties']['SerialNumber']+'.plist')
    record=plistlib.loads(pairing.read_bytes())
    context=tls_context(record)
    queries=[('control_before',None,'ProductVersion'),('version_cold',DOMAIN,VERSION_KEY),
             ('domain',DOMAIN,None),('version_warm',DOMAIN,VERSION_KEY),
             ('minimum_itunes_optional',DOMAIN,'MinITunesVersion'),
             ('certificate',DOMAIN,'FairPlayCertificate'),('control_after',None,'ProductVersion')]
    report=dict(started_utc=utc_now(),read_only=True,query_timeout_seconds=args.timeout,
                version_key=VERSION_KEY,queries=[])
    successes={}
    versions={}
    for name,domain,key in queries:
        query={'Request':'GetValue'}
        if domain:query['Domain']=domain
        if key:query['Key']=key
        row=dict(name=name,query=query,started_utc=utc_now())
        connection=None
        started=time.monotonic()
        try:
            connection=mux_connect(device['DeviceID'],62078)
            session=exchange(connection,dict(Request='StartSession',HostID=record['HostID'],
                                            SystemBUID=record['SystemBUID']))
            if not session.get('EnableSessionSSL') or 'SessionID' not in session:
                raise RuntimeError('Existing paired TLS session was not established')
            connection=wrap_pinned(context,connection,record)
            connection.settimeout(args.timeout)
            sent=time.monotonic()
            reply=exchange(connection,query)
            row['query_seconds']=round(time.monotonic()-sent,3)
            value=reply.get('Value')
            expected_type=dict if name=='domain' else bytes if name=='certificate' else str
            successes[name]=(reply.get('Request')=='GetValue' and 'Error' not in reply
                             and isinstance(value,expected_type) and bool(value))
            if name=='domain' and isinstance(value,dict):
                versions[name]=value.get(VERSION_KEY)
                successes[name]=successes[name] and isinstance(versions[name],str) and bool(versions[name])
            elif name!='certificate' and isinstance(value,str):
                versions[name]=value
            row['has_expected_value']=successes[name]
            row['reply']={k:shape(v) if k=='Value' else v for k,v in reply.items()}
            if key in ('ProductVersion',VERSION_KEY,'MinITunesVersion') and isinstance(reply.get('Value'),str):
                row['reply']['Value']=reply['Value']
            if name=='certificate':
                report['fairplay_certificate_present']=isinstance(reply.get('Value'),bytes) and bool(reply['Value'])
            exchange(connection,dict(Request='StopSession',SessionID=session['SessionID']))
        except Exception as error:
            row['error']=type(error).__name__+': '+str(error)
        finally:
            if connection:connection.close()
        row['total_seconds']=round(time.monotonic()-started,3)
        report['queries'].append(row)
        (args.output/'itunes-probe.json').write_text(json.dumps(report,indent=2)+'\n')
        print(json.dumps({k:row[k] for k in ('name','query_seconds','has_expected_value','error') if k in row}),flush=True)
    report['ordinary_queries_have_values']=all(successes.get(name,False) for name in
        ('control_before','version_cold','domain','version_warm','control_after'))
    report['versions_consistent']=(bool(versions.get('version_cold')) and
        versions.get('version_cold')==versions.get('domain')==versions.get('version_warm') and
        bool(versions.get('control_before')) and versions.get('control_before')==versions.get('control_after'))
    report['ordinary_queries_passed']=report['ordinary_queries_have_values'] and report['versions_consistent']
    report['authorization_verified']=False
    report['finished_utc']=utc_now()
    (args.output/'itunes-probe.json').write_text(json.dumps(report,indent=2)+'\n')
    if not report['ordinary_queries_passed']:
        raise SystemExit(1)


if __name__=='__main__':
    main()
