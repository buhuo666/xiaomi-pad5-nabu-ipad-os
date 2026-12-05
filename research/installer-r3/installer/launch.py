"""Interactive front door for the bundled Python interpreter."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from core import load
import main

print('Nabu iPadOS 部署工具（Windows 便携版）')
print('需要解锁 Bootloader、Android root 和 USB 调试。清空 Android 数据前会再次确认。')
print('默认安装 hackios010 完整修复版（新 Data 自动初始化蓝牙及越狱环境）。机型、RAM、分区、槽位、MAC 和 Recovery 匹配均自动检测。')
profile='hackios010'
mode='auto'
if '--rebuild' in sys.argv:
    print('1. 保留 Android 和分区，重装 iPadOS；新会话不备份旧 ESP 和日志')
    print('2. 全新部署：清空 Android 和 iPadOS，选择容量；新会话不备份旧 ESP 和日志')
    selected=input('重建方式 [1]: ').strip() or '1'
    if selected not in ('1','2'):raise SystemExit('无效重建方式')
    mode='reinstall' if selected=='1' else 'resize'
default=str(main.default_session())
session=Path(input('独立工作目录（可输入原目录接续）['+default+']: ').strip().strip('"') or default)
if (session/'deployment-state.json').exists():
    profile=load(session/'deployment-state.json')['profile_name'];print('沿用已有会话版本：'+profile)
print('hackios010 系统镜像：'+main.IPSW_LABEL+'；本包不含 OS 与 SystemOS。')
ipsw=input('已有匹配 IPSW 的完整路径（留空自动下载或复用已校验资源）: ').strip().strip('"')
if not ipsw:print('优先复用已校验的 iPad7,3 系统资源；没有资源时从 Apple 自动直连下载 IPSW。')
action='resources' if '--resources-only' in sys.argv else 'start'
args=['main.py',action,'--session',str(session),'--profile',profile,'--mode',mode]
if ipsw:args+=['--ipsw',ipsw]
if '--plan-only' in sys.argv:args+=['--plan-only']
sys.argv=args
try:main.main()
except Exception as e:print('已停止：'+str(e));raise SystemExit(1)
