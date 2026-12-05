"""Build saved project Metal source with the retained project-local Rust archive."""
import argparse,hashlib,json,os,plistlib,shutil,subprocess
from pathlib import Path
from check_darwinboot_8796 import host_command,host_path
from nabu_codesign import check_signature
R=Path(__file__).resolve().parents[1]

def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);p.add_argument('--source',type=Path);p.add_argument('--rust-archive',type=Path);a=p.parse_args()
    config=json.loads((R/'configs/nabu-metal-default.json').read_text())
    baseline=R/config['artifact_directory'];source=a.source.resolve() if a.source else R/config['source_directory'];archive=a.rust_archive.resolve() if a.rust_archive else R/config['rust_archive']
    if not a.rust_archive:assert sha(archive)==config['rust_archive_sha256']
    out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    temporary=out/'tmp';temporary.mkdir()
    prior=json.loads((baseline/'build-report.json').read_text());report={'result':'building','source':str(source),'rust_archive_reused':str(archive),'rust_archive_sha256':sha(archive),'commands':[],'device_executed':False}
    def save():(out/'build-report.json').write_text(json.dumps(report,indent=2)+'\n')
    def run(cmd,label):
        command=host_command(['env','TMPDIR='+host_path(temporary),*cmd])
        report['commands'].append(command);save();result=subprocess.run(command,capture_output=True,env={**os.environ,'TEMP':str(temporary),'TMP':str(temporary)})
        (out/(label+'.log')).write_bytes(result.stdout+result.stderr)
        if result.returncode:print((result.stdout+result.stderr).decode(errors='replace')[-6000:]);result.check_returncode()
        return result.stdout.decode(errors='replace')
    def old(tool):
        cmd=next(c for c in prior['commands'] if tool in c)
        return cmd[4:] if cmd[:4]==['wsl','-d','Ubuntu-24.04','--'] else cmd[:]
    cc=old('clang++-18');cc[cc.index('-I')+1]=host_path(source);cc[cc.index('-c')+1]=host_path(source/'NativeBridgeMetalFrontend.mm');cc[cc.index('-o')+1]=host_path(out/'frontend.o');run(cc,'compile-frontend')
    cc=old('clang-18');cc[cc.index('-c')+1]=host_path(source/'NativeMetalLibraryContract.m');cc[cc.index('-o')+1]=host_path(out/'contract.o');run(cc,'compile-contract')
    link=old('ld64.lld-18');link=[host_path(out/'frontend.o') if token.endswith('/frontend.o') else host_path(out/'contract.o') if token.endswith('/contract.o') else host_path(archive) if token.endswith('/libadreno_metal_bridge.a') else token for token in link]
    target=out/config['library'];link[link.index('-o')+1]=host_path(target);run(link,'link');run(['llvm-strip-18','-x',host_path(target)],'strip')
    shutil.copyfile(baseline/'entitlements.plist',out/'entitlements.plist');sign=next(c for c in prior['commands'] if '-Cadhoc' in c);sign=sign[4:] if sign[:4]==['wsl','-d','Ubuntu-24.04','--'] else sign[:]
    sign=[('-S'+host_path(out/'entitlements.plist')) if token.startswith('-S') else host_path(target) if token.endswith('/libnabu-metal-frontend.dylib') else token for token in sign];run(sign,'sign')
    report['code_directories']=check_signature(target,plistlib.loads((out/'entitlements.plist').read_bytes()))
    before=set(run(['llvm-nm-18','-gj','--defined-only',host_path(baseline/config['library'])],'baseline-exports').splitlines());after=set(run(['llvm-nm-18','-gj','--defined-only',host_path(target)],'exports').splitlines());assert before==after
    report.update(result='signed_not_deployed',sha256=sha(target),bytes=target.stat().st_size,preserved_exports=len(before),added_exports=sorted(after-before));save();print(json.dumps({k:report[k] for k in ['result','sha256','bytes','preserved_exports']}))
if __name__=='__main__':main()
