#!/usr/bin/env python3
"""Create the combined temporary-boot staging command from the last qualified chain."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
old = json.loads((ROOT / 'log/host/lag-20261114-01/repair256-stage-command.json').read_text())
replace = {
    '--output': 'artifacts/nabu-chain-pen-dirty256',
    '--kernel': 'artifacts/nabu-pen-dirty256-kernel/kernel.native-apfs.macho',
    '--bootstrap': 'artifacts/nabu-bootstrap-pen-dirty256-r3/bootstrap.apfs',
    '--config': 'log/host/gpu-v234/unixnu.toml',
    '--log-preparation': 'log/host/lag-20261114-01/pen-dirty256-log-preparation-r3/preparation.json',
}
command = list(old)
for i, value in enumerate(command):
    if value in replace:
        command[i + 1] = replace[value]
while '--wifi-mac-file' in command:
    index = command.index('--wifi-mac-file')
    del command[index:index + 2]
while '--wlan-native-service' in command:
    command.remove('--wlan-native-service')
args = command[command.index('--apply') + 1:]
config = ROOT / 'log/host/gpu-v234/unixnu.toml'
text = config.read_text()
old_args = text.split('args = "', 1)[1].split('"', 1)[0]
managed = {'nabu-touch=0', 'nabu-touch=1', 'nabu-penkb=1', 'nabu-pen=1', 'nabu-pen-range=8', 'nabu-dirty=1'}
tokens = [token for token in old_args.split() if token not in managed]
tokens += ['nabu-touch=0', 'nabu-penkb=1', 'nabu-pen=1', 'nabu-pen-range=8', 'nabu-dirty=1']
new_args = ' '.join(tokens)
config.write_text(text.replace(old_args, new_args), newline='\n')
stage = ROOT / 'log/host/lag-20261114-01/pen-dirty256-stage-command.json'
stage.write_text(json.dumps(command, indent=2) + '\n')
(ROOT / 'log/host/lag-20261114-01/pen-dirty256-boot-args.json').write_text(json.dumps({
    'old_args': old_args, 'new_args': new_args, 'required': ['nabu-touch=0', 'nabu-penkb=1', 'nabu-pen=1', 'nabu-dirty=1'],
}, indent=2) + '\n')
print(json.dumps({'stage_command': str(stage), 'config': str(config), 'args_bytes': len(new_args.encode()) + 1}))
