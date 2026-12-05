#!/usr/bin/env python3
"""Run the production surface cache with real ARC/IOSurface and injected bridge outcomes."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

from build_nabu_surface_import_cache import stage_surface_import_cache

ROOT=Path(__file__).resolve().parents[1]
HARNESS=(ROOT/'tools/fixtures/nabu_surface_import_cache.mm').read_text(encoding='utf-8')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--source-input',type=Path)
    p.add_argument('--stage-only',action='store_true')
    args=p.parse_args();out=args.output.resolve();out.mkdir(parents=True,exist_ok=True)
    source=out/'cache.mm'
    source.write_bytes((ROOT/'tools/fixtures/nabu_surface_import_cache.mm').read_bytes())
    shutil.copyfile(ROOT/'patches/nabu-metal/NativeMetalSurfaceImports.inc',out/'NativeMetalSurfaceImports.inc')
    if args.source_input:
        stage=out/'frontend';stage.mkdir(exist_ok=True)
        original=(args.source_input/'NativeBridgeMetalFrontend.mm').read_text(encoding='utf-8')
        (stage/'NativeBridgeMetalFrontend.mm').write_text(original,encoding='utf-8')
        stage_surface_import_cache(ROOT,stage)
        updated=(stage/'NativeBridgeMetalFrontend.mm').read_text(encoding='utf-8')
        if '#include "NativeMetalSurfaceImports.inc"' in original:
            assert updated==original
        else:
            begin=original.index('static NSMapTable<NSValue *,NBBuffer *> *gSurfaceImports;')
            end=original.index('static uint64_t textureRotation(',begin)
            assert updated==original[:begin]+'#include "NativeMetalSurfaceImports.inc"\n\n'+original[end:]
        assert (stage/'NativeMetalSurfaceImports.inc').read_bytes()==(ROOT/'patches/nabu-metal/NativeMetalSurfaceImports.inc').read_bytes()
    if args.stage_only:
        print('Only the recorded cache region changed; ARC execution still requires macOS');return
    if sys.platform!='darwin':p.error('Actual ARC/IOSurface checks require macOS')
    command=['xcrun','--sdk','macosx','clang++','-std=c++17','-O1','-g','-fobjc-arc',
             '-Wall','-Wextra','-Werror','-Wno-deprecated-declarations','-fsanitize=address,undefined',
             '-fno-omit-frame-pointer',source,'-framework','Foundation','-framework','Metal',
             '-framework','IOSurface','-o',out/'cache']
    for label,argv in [('compile',command),('run',[out/'cache'])]:
        r=subprocess.run(list(map(str,argv)),capture_output=True,timeout=120)
        (out/(label+'.log')).write_bytes(r.stdout+r.stderr)
        if r.returncode:raise RuntimeError((r.stdout+r.stderr).decode(errors='replace')[-6000:])
    report=dict(passed=True,actual_arc=True,actual_iosurface=True,production_cache_used=True,
                idle_reuse_expiry_and_budget_checked=True,idle_bytes=64*1024*1024,idle_count=16,idle_age_us=500000,
                release_outside_mutex=True,concurrent_callers=64,device_oom_retry_limit=1,
                texture_and_pending_runtime_ownership_preserved=True,
                mocked=['Vulkan bridge allocation/failure','pending GPU runtime owner'],device_executed=False)
    (out/'report.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))


if __name__=='__main__':main()
