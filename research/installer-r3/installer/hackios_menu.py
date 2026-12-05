"""Use the exact tested010 arguments with the portable three-entry daily menu."""
import json,tomllib
from core import require

LOG=('nabu-log-slot=1','nabu-log-span=8')

def verify_installed(raw):
    from pathlib import Path
    source=(Path(__file__).resolve().parents[1]/'artifacts/hackios010/menu.toml').read_text(encoding='utf8')
    rendered,_,_=build(source)
    require(tomllib.loads(raw.decode('utf8')) in (tomllib.loads(source),tomllib.loads(rendered)),
            '不是匹配 hackios010 的原始或便携菜单')

def build(raw):
    menu=tomllib.loads(raw);entries=menu['entry']
    require([e['id'] for e in entries]==['hackios010-log','hackios010-daily','reset'],'hackios010 source menu differs')
    logged,daily,reset=entries
    require(logged['type']==daily['type']=='xnu' and logged['path']==daily['path'] and logged['initrd']==daily['initrd'],
            'hackios010 boot images differ')
    args=logged['args'].split()
    require(all(args.count(x)==1 for x in (*LOG,'nabu-test-package=hackios010'))
            and daily['args'].split()==[x for x in args if x not in LOG],'hackios010 diagnostic arguments differ')
    require(reset['type']=='action' and reset['action']=='reset','Android menu action differs')
    for e in (logged,daily):
        require(len(e['args'].encode())+1<=608,'Boot arguments exceed608 bytes')
        e['path']=r'\EFI\Nabu16\Payloads\kernel.macho'
        e['initrd']=r'\EFI\Nabu16\Payloads\bootstrap-install.apfs'
    daily['title']='hackios010 - iPadOS - No Log';logged['title']='hackios010 - iPadOS - With Log'
    menu['entry']=[daily,logged,reset];menu['boot']['default']=daily['id']
    sections=['version = 1']
    for kind in ('boot','ui'):
        sections.append('['+kind+']\n'+'\n'.join(k+' = '+json.dumps(v) for k,v in menu[kind].items()))
    for kind in ('driver','entry'):
        for row in menu[kind]:sections.append('[['+kind+']]\n'+'\n'.join(k+' = '+json.dumps(v) for k,v in row.items()))
    out='\n\n'.join(sections)+'\n';require(tomllib.loads(out)==menu,'Menu roundtrip failed')
    return out,daily['id'],len(logged['args'].encode())+1
