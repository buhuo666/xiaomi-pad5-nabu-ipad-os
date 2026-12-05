"""User-selected IPSW: check the actual manifest before starting the wizard's device work."""
import hashlib,plistlib,zipfile
from pathlib import Path
LABEL='iPad Pro（2017，10.5 英寸，Wi-Fi；iPad7,3 / j207ap）iPadOS 16.5（20F66）'
def check(path,cfg):
    p=Path(path)
    expected=f"需要 {cfg['product']} / {cfg['device_class']} iPadOS {cfg['version']}（{cfg['build']}），文件 {cfg['url'].rsplit('/',1)[-1]}。留空可以自动下载。"
    try:
        with zipfile.ZipFile(p) as z:
            items=[i for i in z.infolist() if i.filename=='BuildManifest.plist']
            if len(items)!=1 or not 0<items[0].file_size<=16*1024*1024:raise ValueError('IPSW 缺少唯一可读的 BuildManifest')
            raw=z.read(items[0]);m=plistlib.loads(raw);product=m.get('SupportedProductTypes',[]);build=m.get('ProductBuildVersion','?');version=m.get('ProductVersion','?')
            if cfg['product'] not in product or version!=cfg['version'] or build!=cfg['build']:
                raise ValueError('所选 IPSW 机型或版本不同：'+', '.join(str(x)[:32] for x in product[:12])+f' / {version} ({build})')
            if hashlib.sha256(raw).hexdigest()!=cfg['buildmanifest_sha256'] or p.stat().st_size!=cfg['total_bytes']:
                raise ValueError('IPSW 清单或文件大小与已验证镜像不一致')
            selected=[e for e in m['BuildIdentities'] if e['Info']['DeviceClass']==cfg['device_class'] and e['Info']['RestoreBehavior']=='Erase']
            if len(selected)!=1:raise ValueError('IPSW 缺少唯一的 '+cfg['device_class']+' Erase 系统资源')
            for k in ('OS','Cryptex1,SystemOS'):z.getinfo(selected[0]['Manifest'][k]['Info']['Path'])
    except (ValueError,OSError,KeyError,TypeError,AttributeError,zipfile.BadZipFile,plistlib.InvalidFileException) as e:
        raise ValueError(f'{e}。{expected}') from e
    return dict(product=cfg['product'],device_class=cfg['device_class'],build=build,version=version,manifest_sha256=hashlib.sha256(raw).hexdigest())
