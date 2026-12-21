#!/usr/bin/env python3
"""Extract the supplied Twiggy dataset into backend/data for import at startup."""
import argparse, zipfile
from pathlib import Path
p=argparse.ArgumentParser(); p.add_argument('zip_file'); args=p.parse_args()
root=Path(__file__).resolve().parents[1]/'backend'/'data'; root.mkdir(parents=True,exist_ok=True)
with zipfile.ZipFile(args.zip_file) as z:
    safe=[]
    for name in z.namelist():
        target=(root/name).resolve()
        if root.resolve() not in target.parents and target!=root.resolve(): raise SystemExit('Unsafe archive path: '+name)
        safe.append(name)
    z.extractall(root)
print(f'Extracted {len(safe)} entries into {root}')
print('Restart the API to import restaurants and dishes.')
