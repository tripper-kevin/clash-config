"""Compile locally maintained domain rules with Mihomo's MRS converter."""

import argparse
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import yaml

from sync_configs import LOCAL_DOMAINS, ROOT, local_classical_rules


def build(mihomo):
    config = yaml.safe_load((ROOT / 'Merge.yaml').read_text(encoding='utf-8-sig'))
    source = yaml.safe_load((ROOT / LOCAL_DOMAINS).read_text(encoding='utf-8-sig'))
    providers = config['rule-providers']
    compiled = {}
    with TemporaryDirectory() as directory:
        input_path = Path(directory) / 'domains.txt'
        for name in source:
            rows, _, _ = local_classical_rules(name, providers[name], ROOT)
            domains = []
            for row in rows:
                kind, domain = row.split(',', 1)
                domains.append(f'+.{domain}' if kind == 'DOMAIN-SUFFIX' else domain)
            input_path.write_text('\n'.join(domains) + '\n', encoding='utf-8')
            target = Path(directory) / f'{name}.mrs'
            subprocess.run([mihomo, 'convert-ruleset', 'domain', 'text', input_path, target], check=True)
            compiled[target.name] = target.read_bytes()

    output_dir = ROOT / 'rules/mrs'
    output_dir.mkdir(exist_ok=True)
    for name, content in compiled.items():
        (output_dir / name).write_bytes(content)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mihomo', default='mihomo', help='Path to the Mihomo executable')
    build(parser.parse_args().mihomo)
