"""Compile the public, pinned WebKit source. Collect real SDK and build results."""
from pathlib import Path
from collections import deque
import hashlib,json,os,plistlib,re,shutil,subprocess,sys,tempfile,time

ROOT=Path(__file__).resolve().parent
SRC=ROOT/'webkit';OUT=ROOT/'evidence';DD=Path(os.environ.get('RUNNER_TEMP','/tmp'))/'webkit021-dd'
SCHEME='Everything up to WebKit'
CONFIG=os.environ.get('WK021_CONFIGURATION','Production');assert CONFIG in ('Release','Production')
OUT.mkdir(exist_ok=True)
lock=json.loads((ROOT/'source.json').read_bytes())
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
def save(n,obj):(OUT/n).write_text(json.dumps(obj,indent=2)+'\n')
def info(*args,env=None,cwd=None):
    return subprocess.check_output(list(map(str,args)),env=env,cwd=cwd,stderr=subprocess.STDOUT,text=True).strip()
def sdk():
    rows=[];apps=sorted({p.resolve() for p in Path('/Applications').glob('Xcode*.app')})
    for app in apps:
        if 'beta' in app.name.lower():continue
        d=app/'Contents/Developer';env={**os.environ,'DEVELOPER_DIR':str(d)}
        try:
            v=info('xcrun','--sdk','iphoneos','--show-sdk-version',env=env);vnum=tuple(map(int,v.split('.')))
            x=info('xcodebuild','-version',env=env);s=Path(info('xcrun','--sdk','iphoneos','--show-sdk-path',env=env))
        except (ValueError,subprocess.CalledProcessError):continue
        rows.append((vnum,str(app),dict(developer=str(d),xcode=x,sdk=str(s),sdk_version=v)))
    assert rows,'No iPhoneOS SDK'
    # xcrun can link with an SDK even if xcodebuild has no eligible device
    # platform. Check destinations on the actual workspace before selecting.
    candidates=[r for r in rows if r[0]>=(16,5)];assert candidates
    order=sorted(candidates,key=lambda r:(r[0]!=(18,5),r[0],r[1]));destinations={};chosen=None
    for v,_,candidate in order:
        env={**os.environ,'DEVELOPER_DIR':candidate['developer']}
        p=subprocess.run(['xcodebuild','-workspace','WebKit.xcworkspace','-scheme',SCHEME,'-configuration',CONFIG,'-sdk','iphoneos','-showdestinations','IPHONEOS_DEPLOYMENT_TARGET=16.5'],cwd=SRC,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=100)
        destinations[candidate['xcode']]=p.stdout
        available=p.stdout.partition('Available destinations for')[2].partition('Ineligible destinations')[0]
        if p.returncode==0 and re.search(r'platform:iOS\s*,[^\n]*DVTiPhonePlaceholder',available,re.I):
            chosen=candidate;break
    save('destinations.json',destinations)
    mode='workspace' if chosen else 'ordered-projects'
    if not chosen:chosen=order[0][2]
    env={**os.environ,'DEVELOPER_DIR':chosen['developer']}
    details=dict(selected=chosen,available=[r[2] for r in rows],os=info('sw_vers'),arch=info('uname','-m'),free_gib=shutil.disk_usage(ROOT).free//(1<<30))
    save('sdk.json',details);print(json.dumps(details))
    with open(os.environ['GITHUB_ENV'],'a') as f:f.write('DEVELOPER_DIR='+chosen['developer']+'\nWK021_MODE='+mode+'\n')
    probe=DD.parent/'wk021-probe.m';lib=probe.with_suffix('.dylib')
    probe.write_text('#import <Foundation/Foundation.h>\nNSString *buildProbe(void) { return @"WebKit"; }\n')
    subprocess.run(['xcrun','--sdk','iphoneos','clang','-arch','arm64','-isysroot',chosen['sdk'],'-miphoneos-version-min=16.5','-dynamiclib',str(probe),'-framework','Foundation','-o',str(lib)],check=True,env=env)
    vtool=info('xcrun','vtool','-show-build',lib,env=env);assert re.search(r'platform\s+IOS\b',vtool) and re.search(r'minos\s+16\.5\b',vtool)
    save('sdk-probe.json',dict(sha256=sha(lib),load_commands=vtool,scope='Toolchain only; not a framework'))
def patch():
    assert info('git','rev-parse','HEAD',cwd=SRC)==lock['commit']
    assert all(sha(SRC/k)==h for k,h in lock['base_hashes'].items())
    p=ROOT/'changes.patch';assert sha(p)==lock['patch_sha256']
    for args in (['--check'],[]):subprocess.run(['git','apply',*args,str(p)],cwd=SRC,check=True)
    ns=set(info('git','diff','--name-only',cwd=SRC).splitlines());assert ns==set(lock['base_hashes'])
    save('patch.json',dict(commit=lock['commit'],patch=sha(p),outputs={k:sha(SRC/k) for k in sorted(ns)}))
def ordered():
    # Explicit iPhoneOS SDK / arm64 still applies in project mode. No
    # simulator or macOS product substitutes for a missing device product.
    for rel in ('Source/ThirdParty/libwebrtc','Source/ThirdParty/ANGLE','Source/bmalloc','Source/WTF','Source/JavaScriptCore','Source/WebGPU','Source/WebCore','Source/WebInspectorUI','Source/WebKit'):
        q=Path(rel);cmd=['xcodebuild','-project',str(q/(q.name+'.xcodeproj')),'-configuration',CONFIG,'-sdk','iphoneos','ARCHS=arm64','ONLY_ACTIVE_ARCH=NO','IPHONEOS_DEPLOYMENT_TARGET=16.5','CODE_SIGNING_ALLOWED=NO','CODE_SIGNING_REQUIRED=NO','COMPILER_INDEX_STORE_ENABLE=NO','ENABLE_USER_SCRIPT_SANDBOXING=NO','SYMROOT='+str(DD/'Build/Products'),'OBJROOT='+str(DD/'Build/Intermediates.noindex'),'build']
        print(' '.join(cmd),flush=True);ret=subprocess.run(cmd,cwd=SRC); 
        if ret.returncode:raise SystemExit(ret.returncode)
def build():
    if CONFIG=='Release':
        # The aggregate schedules JSC's generator before the parallel WTF
        # Headers phase installs this public Ruby script on an empty runner.
        helper=SRC/'Source/WTF/Scripts/generate-unified-source-bundles.rb'
        assert sha(helper)=='82cf27d39d246700fe1e5f824fd6df396b27464031b09ddcf882825071751642'
        target=DD/'Build/Products/Release-iphoneos/usr/local/include/wtf/Scripts'/helper.name
        target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(helper,target);assert sha(target)==sha(helper)
        save('generator.json',dict(source=str(helper.relative_to(SRC)),sha256=sha(helper)))
    cmd=['xcodebuild','-workspace','WebKit.xcworkspace','-scheme',SCHEME,'-configuration',CONFIG,'-sdk','iphoneos','-destination','generic/platform=iOS','-derivedDataPath',str(DD),'-jobs',str(min(4,os.cpu_count() or 2)),'ARCHS=arm64','ONLY_ACTIVE_ARCH=NO','IPHONEOS_DEPLOYMENT_TARGET=16.5','CODE_SIGNING_ALLOWED=NO','CODE_SIGNING_REQUIRED=NO','COMPILER_INDEX_STORE_ENABLE=NO','ENABLE_USER_SCRIPT_SANDBOXING=NO','build']
    if os.environ.get('WK021_MODE')=='ordered-projects':cmd=[sys.executable,'-B',str(ROOT/'ci.py'),'ordered']
    save('invocation.json',dict(command=cmd,free_gib=shutil.disk_usage(ROOT).free//(1<<30)));print(' '.join(cmd),flush=True)
    start=time.monotonic();errors=[];tail=deque(maxlen=100);count=0;targets=set();last=start
    with (OUT/'build.log').open('w') as f:
        p=subprocess.Popen(cmd,cwd=SRC,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,errors='replace',bufsize=1)
        for line in p.stdout:
            count+=1;f.write(line);tail.append(line.rstrip()[:1500])
            m=re.search(r"\(in target '([^']+)'",line)
            if m:targets.add(m.group(1))
            if re.search(r'(?:fatal )?error:|\*\* BUILD FAILED|not found|no such file|LoadError|failed with a nonzero|missing and no fallback',line,re.I) and len(errors)<80:
                errors.append(line.rstrip()[:1500]);print(errors[-1],flush=True)
            if time.monotonic()-last>=35:print('xcodebuild lines:',count,'last:',line.rstrip()[:140],flush=True);last=time.monotonic();f.flush()
        rc=p.wait()
    save('build.json',dict(exit=rc,seconds=round(time.monotonic()-start,1),lines=count,targets=sorted(targets),errors=errors,last=list(tail)))
    if rc:raise SystemExit(rc)
def verify():
    result={};products=ROOT/'products';products.mkdir()
    for n in ('WebCore','WebKit'):
        fws=[p for p in (DD/'Build/Products').glob('*/'+n+'.framework') if (p/n).is_file()]
        assert len(fws)==1,(n,fws);fw=fws[0];exe=fw/n
        arch=info('xcrun','lipo','-archs',exe);buildinfo=info('xcrun','vtool','-show-build',exe);links=info('xcrun','otool','-L',exe)
        assert arch=='arm64' and re.search(r'platform\s+IOS\b',buildinfo) and re.search(r'minos\s+16\.5\b',buildinfo)
        version=plistlib.loads((fw/'Info.plist').read_bytes())['CFBundleVersion'];expected='8615.2.9.10.3' if CONFIG=='Production' else '615.2.9.10.3+';assert version==expected,(n,version,expected)
        exports=info('xcrun','nm','-gjU',exe);assert len(exports.splitlines())>50 and exe.stat().st_size>1<<20
        (OUT/(n+'-exports.txt')).write_text(exports+'\n')
        archive=products/(n+'.zip');subprocess.run(['ditto','-c','-k','--keepParent',str(fw),str(archive)],check=True)
        result[n]=dict(version=version,sha256=sha(exe),bytes=exe.stat().st_size,arch=arch,platform=buildinfo,dependencies=links,uuid=info('xcrun','dwarfdump','--uuid',exe),exports=len(exports.splitlines()),zip_sha256=sha(archive))
    save('frameworks.json',dict(configuration=CONFIG,frameworks=result,abi_compared_to_installed=False,device_loaded=False,device_ready=False))
if __name__=='__main__':{'sdk':sdk,'patch':patch,'build':build,'ordered':ordered,'verify':verify}[sys.argv[1]]()
