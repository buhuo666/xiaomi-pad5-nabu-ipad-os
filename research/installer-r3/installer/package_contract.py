"""Bind the portable release, donor OS and target session before device access."""
from pathlib import Path
from core import load,require,digest

KIT=Path(__file__).resolve().parents[1]

def enabled():return load(KIT/'configs/release.json')['enabled_profiles']

def check_session(root,profile_name):
    root=Path(root);release=load(KIT/'configs/release.json')
    require(profile_name in release['enabled_profiles'],'此包只部署 hackios010；旧版本会话请使用原版本工具接续。')
    cfg=load(root/'configs/firmware.json');expected=load(KIT/'configs/firmware.json')
    require(cfg==expected,'原会话 OS 与 hackios010 不同，不能混用 iPad7,11 和 iPad7,3 资源。')
    saved=load(root/'configs/release.json')
    # Shipping the OS separately does not change the already-bound installation.
    delivery_only={'offline_system_included','distribution_revision'}
    require({k:v for k,v in saved.items() if k not in delivery_only}==
            {k:v for k,v in release.items() if k not in delivery_only},
            '原工作目录不是同一个 hackios010 部署版本。')
    profile=load(KIT/'configs/deployment-profiles.json')[profile_name]
    if (root/'deployment-state.json').exists():
        state=load(root/'deployment-state.json')
        require(state['profile_name']==profile_name and state['profile']==profile,'已有会话的启动配置与发行包不同。')
    for key,want in [('kernel','kernel_sha256'),('install_bootstrap','bootstrap_sha256')]:
        require(digest(root/profile[key])==release[want],'原工作目录内核或初始化镜像与 hackios010 不同。')
    if (root/'configs/selected-layout.json').exists():
        require(load(root/'configs/selected-layout.json')['system_windows']==load(KIT/'configs/nabu-storage-layout.json')['system_windows'],
                '原会话的 OS／SystemOS 范围或摘要与 hackios010 不同。')
    return profile

def check_saved(root):
    state=load(Path(root)/'deployment-state.json')
    return check_session(root,state['profile_name'])
