"""Check source-only publication boundaries without reading ignored local inputs."""
from pathlib import Path
import argparse,json,re,subprocess,sys
ROOT=Path(__file__).resolve().parents[1]
DENIED={'.ipsw','.dmg','.img','.img4','.im4p','.apfs','.macho','.dylib','.metallib','.ipa','.mobileprovision','.pem','.p12','.pfx','.key','.zip','.gz','.xz','.7z','.bin','.efi','.elf','.o','.a','.so','.dll','.exe','.bc','.pyc'}
SECRET=re.compile(rb'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|gh[pousr]_[A-Za-z0-9_]{30,}|github_pat_[A-Za-z0-9_]{40,}|AKIA[A-Z0-9]{16}')
def files():
 p=subprocess.run(['git','ls-files','--cached','--others','--exclude-standard','-z'],cwd=ROOT,capture_output=True,check=True)
 return sorted({ROOT/Path(x.decode()) for x in p.stdout.split(b'\0') if x and (ROOT/Path(x.decode())).is_file()})
def main():
 failures=[];paths=files();total=0
 for p in paths:
  rel=p.relative_to(ROOT).as_posix();raw=p.read_bytes();total+=len(raw)
  if p.suffix.lower() in DENIED or p.relative_to(ROOT).parts[0].lower() in {'os','firmware','backup','private','device','log','artifacts'}:failures.append((rel,'forbidden payload path'))
  if raw[:4] in [b'\x7fELF',b'\xcf\xfa\xed\xfe',b'PK\x03\x04',b'IMG4',b'IM4P'] or raw[:2]==b'MZ' or b'\0' in raw[:8192]:failures.append((rel,'binary payload'))
  if SECRET.search(raw):failures.append((rel,'credential pattern'))
  if re.search(rb'<key>(?:HostPrivateKey|RootPrivateKey|EscrowBag|DeviceCertificate)</key>',raw):failures.append((rel,'pairing material'))
  if re.search(rb'C:[/\\]+Users[/\\]+[A-Za-z0-9_-]+[/\\]',raw,re.I):failures.append((rel,'private host identity'))
  if len(raw)>3*1024*1024:failures.append((rel,'unexpected large file'))
  try:raw.decode('utf8')
  except UnicodeDecodeError:failures.append((rel,'non-UTF8 source'))
 manifest=json.loads((ROOT/'configs/generated-fixtures.json').read_text(encoding='utf8'))
 for row in manifest:
  if not (ROOT/row['header']).exists() or not (ROOT/row['source']).exists():failures.append((row['header'],'missing authored shader source'))
 # Only the new curated pages promise internally resolved relative links.
 docs=[ROOT/'README.md',ROOT/'README.en.md',ROOT/'THIRD_PARTY.md',ROOT/'CONTRIBUTING.md',*list((ROOT/'docs').glob('*.md'))]
 for p in docs:
  for link in re.findall(r'\]\(([^)]+)\)',p.read_text(encoding='utf8')):
   if '://' in link or link.startswith('#'):continue
   dest=(p.parent/link.split('#')[0]).resolve()
   if not dest.exists():failures.append((p.relative_to(ROOT).as_posix(),'broken link '+link))
 result=dict(passed=not failures,files=len(paths),bytes=total,authored_bitcode_headers=len(manifest),failures=failures)
 print(json.dumps(result,ensure_ascii=False,indent=2));return int(bool(failures))
if __name__=='__main__':sys.exit(main())
