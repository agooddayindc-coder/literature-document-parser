"""Download public audit inputs; never accesses credentials or official cases."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
COMMIT = '3c582ae1f8073b495179e939bd1b460001373a9d'
REPO = 'https://raw.githubusercontent.com/agooddayindc-coder/literature-document-parser/'
FILES = ['SKILL.md','README.md','requirements.txt','LICENSE','GITHUB_URL.txt',
         'scripts/pdf_flow.py','scripts/check_delivery.py','references/method.md','examples/make_example.py']


def fetch(url):
    with urllib.request.urlopen(url,timeout=60) as response:return response.read()


def main():
    if not (ROOT/'submission/SKILL.md').exists():
        # Public repository layout: audits/2026-12-04 and pdf-column-evidence.
        source = ROOT.parents[1]/'pdf-column-evidence'
        if not (source/'SKILL.md').is_file():raise RuntimeError('Run from the complete public repository checkout.')
        for name in FILES:
            target=ROOT/'submission'/name;target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(source/name,target)
    for name in FILES:
        target=ROOT/'original'/name
        if not target.exists():
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(fetch(REPO+COMMIT+'/pdf-column-evidence/'+name))
    annotations=json.loads((ROOT/'validation/real-anchors.json').read_text('utf-8'))
    for name,desc in annotations['documents'].items():
        target=ROOT/'validation/inputs'/f'{name}.pdf';target.parent.mkdir(parents=True,exist_ok=True)
        if not target.exists():target.write_bytes(fetch(desc['url']))
        actual=hashlib.sha256(target.read_bytes()).hexdigest()
        if actual!=desc['sha256']:raise RuntimeError(f'{name}: input PDF hash changed; do not reuse annotations')
        subprocess.run([sys.executable,str(ROOT/'original/scripts/pdf_flow.py'),'extract',
                        '--pdf',str(target),'--out',str(ROOT/'validation'/f'{name}-original'),
                        '--backend','pymupdf'],check=True)
    print('Prepared public PDFs and original-source snapshots; no official test case was downloaded.')


if __name__=='__main__':main()
