"""Resolve a temporary Recovery before the first partition write."""
from pathlib import Path
import re
from core import digest,load,require,save
PINS = {'11': ('host/recovery/mindows/rec-11.img', 134217728, '154ddd8c31949e79d43229280a0421bdb2018e2b2dd8d10a3d2a28fd1207e551'), '12': ('host/recovery/mindows/rec-12.img', 134217728, '154ddd8c31949e79d43229280a0421bdb2018e2b2dd8d10a3d2a28fd1207e551'), '13': ('host/recovery/mindows/rec-13.img', 134217728, '154ddd8c31949e79d43229280a0421bdb2018e2b2dd8d10a3d2a28fd1207e551'), '14': ('host/recovery/mindows/rec-14.img', 134217728, '9bbdca4f7ce6479ac3ed1a5bac2e78ad2b498c96a38781c2562a7d2c4f35c054'), '15': ('host/recovery/nabu-twrp.img', 39247872, 'bcba6f055abceaa5bce51e63a8898e4e744ddb00207f8aee4df4a90e26305485')}

def select(root,release,override=None):
    root=Path(root);seen=str(release).strip();receipt=root/'recovery-selection.json'
    m=re.match(r'^([0-9]+)(?:[.\s-]|$)',seen);major=int(m[1]) if m else None
    if override is not None:
        img=Path(override).resolve();require(img.is_file(),'指定 Recovery 不存在')
        row=dict(mode='explicit',version=None,path=str(img),sha256=digest(img))
    else:
        directory=(root/'host/recovery').resolve();available={}
        for tag,rel in load(root/'configs/recovery-profiles.json').items():
            require(tag in PINS and rel==PINS[tag][0],'包内 Recovery 配置与发行清单不同：'+tag)
            img=(root/rel).resolve();require(img.is_relative_to(directory),'Recovery 路径超出包内目录')
            if img.is_file():available[int(tag)]=img
        require(available,'没有可用的包内 Recovery；未发起临时启动')
        selected=major if major in available else max(available);img=available[selected]
        rel,size,expected=PINS[str(selected)]
        require(img.stat().st_size==size and digest(img)==expected,'所选包内 Recovery 校验失败：'+rel+'；未发起临时启动')
        row=dict(mode='matched' if major==selected else 'highest-available',version=selected,path=rel,sha256=expected)
    row.update(android_release=seen,temporary=True,boot_method='fastboot boot')
    if receipt.exists():
        prior=load(receipt);require(all(row[k]==prior.get(k) for k in ('path','sha256','boot_method')),'会话已选定其他 Recovery；禁止静默更换')
    save(receipt,row)
    kind={'explicit':'手动指定','matched':'版本匹配','highest-available':'没有匹配项，使用包内最高可用版本'}[row['mode']]
    print(f"Android {seen or '未知'}：{kind}，{row['path']}。Recovery 仅临时启动，不刷写。",flush=True)
    return img
