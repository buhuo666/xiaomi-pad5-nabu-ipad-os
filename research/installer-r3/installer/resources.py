"""Background IPSW download and host-only extraction worker."""
from pathlib import Path
import subprocess
import sys
import time
import os
import shutil
from core import load,save,require,digest


def ready_resources(root):
    """Check the donor and actual bytes before trusting a ready/imported resource set."""
    root=Path(root);cfg=load(root/'configs/firmware.json')
    expected={r['filename']:r for r in load(root/'system/transfer-files.template.json')['files'] if r['filename'].endswith('.apfs')}
    imported=root/'system/import-receipt.json';bundled=root/'system/bundled-system.json'
    if imported.exists():
        receipt=load(imported)
        require(receipt['status']=='extracted-and-verified' and receipt['product']==cfg['product'] and receipt['build']==cfg['build'],
                '已保存资源属于其他 OS；不能混用旧 iPad7,11 镜像。')
        rows=receipt['system_files']
    elif bundled.exists():
        receipt=load(bundled)
        require(receipt['product']==cfg['product'] and receipt['build']==cfg['build']
                and receipt['buildmanifest_sha256']==cfg['buildmanifest_sha256'],'包内系统机型或版本不匹配')
        rows=receipt['files']
    else:return None
    actual={r['filename']:r for r in rows}
    require(set(actual)==set(expected),'系统资源文件清单不同')
    for name,row in expected.items():
        p=root/'system'/name
        require(actual[name]['bytes']==row['bytes'] and actual[name]['sha256']==row['sha256'],'系统资源收据不同')
        require(p.stat().st_size==row['bytes'] and digest(p)==row['sha256'],'系统镜像内容不匹配：'+name)
    rows=[dict(row,source=str(root/'system'/name)) for name,row in expected.items()]
    save(imported,dict(status='extracted-and-verified',product=cfg['product'],build=cfg['build'],
        buildmanifest_sha256=cfg['buildmanifest_sha256'],system_files=rows,device_writes_performed=False))
    save(root/'system/transfer-files.json',dict(files=rows))
    result=dict(status='ready',reused=True,offline_system_verified=True,finished=time.time(),product=cfg['product'])
    save(root/'resources.json',result)
    return result

def reuse_verified_system(root):
    """Reuse pinned, previously imported OS resources from a sibling session."""
    root=Path(root).resolve()
    firmware=load(root/'configs/firmware.json')
    expected={r['filename']:r for r in load(root/'system/transfer-files.template.json')['files'] if r['filename'].endswith('.apfs')}
    for receipt in sorted(root.parent.glob('*/system/import-receipt.json')):
        source=receipt.parent.parent.resolve()
        if source==root:continue
        try:
            info=load(receipt);source_fw=load(source/'configs/firmware.json')
            if info.get('status')!='extracted-and-verified' or info.get('build')!=firmware['build'] or info.get('product')!=firmware['product']:continue
            if source_fw['buildmanifest_sha256']!=firmware['buildmanifest_sha256']:continue
            rows={r['filename']:r for r in info['system_files']}
            if set(rows)!=set(expected):continue
            if not all(rows[n]['bytes']==e['bytes'] and rows[n]['sha256']==e['sha256'] and (source/'system'/n).stat().st_size==e['bytes'] and digest(source/'system'/n)==e['sha256'] for n,e in expected.items()):continue
        except (OSError,ValueError,KeyError):continue
        # Do not replace outputs from an interrupted unrelated import.
        if any((root/'system'/name).exists() for name in expected):continue
        copied=[]
        for name,item in expected.items():
            src=source/'system'/name;dst=root/'system'/name
            try:
                os.link(src,dst);method='hardlink'
            except OSError:
                require(shutil.disk_usage(root).free>src.stat().st_size+64*1024**2,'复用系统资源需要更多空间，目标卷不支持硬链接')
                shutil.copy2(src,dst);method='copy'
            copied.append(dict(item,source=str(dst),reuse_method=method))
        updated=dict(info,system_files=copied,reused_from=str(source),device_writes_performed=False)
        save(root/'system/import-receipt.json',updated)
        save(root/'system/transfer-files.json',dict(files=copied))
        result=dict(status='ready',reused=True,reused_from=str(source),finished=time.time(),
                    verification='prior import receipt matches pinned build, hashes and current file lengths')
        save(root/'resources.json',result)
        print('复用已校验的本地系统资源：'+str(source),flush=True)
        return result
    return None

def prepare(root,ipsw=None,proxy=None):
    root=Path(root);status=root/'resources.json'
    lock=root/'resource-worker.lock'
    with lock.open('x') as f:f.write(str(os.getpid()))
    def run(name,*args):
        subprocess.run([str(root/'host/python/python.exe'),'-X','utf8',str(root/'tools'/name),*map(str,args)],check=True,cwd=root)
    try:
        if ready_resources(root):return
        if reuse_verified_system(root):return
        # Resuming old sessions also needs the progress-aware importer and helper.
        for name in ('fetch_full_ipsw.py','import_system.py','resource_progress.py'):
            source=Path(__file__).resolve().parents[1]/'tools'/name
            target=root/'tools'/name
            if source.resolve()!=target.resolve():shutil.copy2(source,target)
        if ipsw is None:
            save(status,dict(status='downloading',started=time.time(),connection='proxy' if proxy else 'direct'))
            run('fetch_full_ipsw.py',*(['--proxy',proxy] if proxy else []))
            cfg=load(root/'configs/firmware.json')
            ipsw=root/cfg['directory']/'original'/cfg['url'].rsplit('/',1)[-1]
        save(status,dict(status='extracting',ipsw=str(ipsw)))
        run('import_system.py','--ipsw',ipsw)
        save(status,dict(status='ready',finished=time.time(),ipsw=str(ipsw)))
    except BaseException as error:
        save(status,dict(status='failed',error=str(error)));raise
    finally:lock.unlink(missing_ok=True)
