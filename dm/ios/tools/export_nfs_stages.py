"""Build the missing Hot Pursuit 1.0.3 stages from the user's SHADERS.BNDL.

Usage: export_nfs_stages.py SHADERS.BNDL Resources/dm/shader_map.tsv out
Only generated stage keys and local Metal libraries go into the signed app.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

DM = Path(__file__).resolve().parents[2]
TITLE = '010029B0118E8000'
CHAIN = '3fa577586319'
BASE = '17136808c1045cc81bde8b664af267fb7dd5a0da571b99d678fe50d66ad6ffb1'
STAGES = '54aedecad97540e6608acb1309e805de64d83771072eb08079a25406fd92b027'


def export(work, stages, dest):
    import romfs_image
    from export_pokken_stages import build_nonpoint
    index = json.dumps(stages, sort_keys=True, separators=(',', ':')).encode()
    if hashlib.sha256(index).hexdigest() != STAGES:
        raise ValueError('Unexpected BND2 stage set')
    image = work / 'ios' / f'b-{CHAIN}.img'
    source = work / 'cache' / f'b-{CHAIN}.img'
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        folder = Path(tmp)
        with image.open('rb') as stream:
            for name, (directory, off, size) in romfs_image.read_index(image).items():
                if (directory or not re.fullmatch(r'[0-9a-f]{16}_b[a-z]*\.(json|metallib)', name)
                        or name[:16] not in stages):
                    raise ValueError(name)
                stream.seek(off)
                data = stream.read(size)
                if len(data) != size:
                    raise ValueError('Truncated shader image')
                if name.endswith('.json'):
                    meta = json.loads(data)
                    if (meta['chain'] != CHAIN or meta['key'] != Path(name).stem or
                            meta['stage'] != {'vertex': 'vs', 'pixel': 'ps'}[stages[name[:16]]]):
                        raise ValueError('Mismatched shader ' + name)
                elif not data.startswith(b'MTLB'):
                    raise ValueError('Expected a compiled library')
                (folder / name).write_bytes(data)
        for key in stages:
            if not all((folder / (key + suffix)).is_file() for suffix in ('_b.json', '_b.metallib')):
                raise ValueError('Incomplete stage ' + key)
        # Reuse the retained renderer's non-point ABI, with isolated scratch files.
        vertices = [key for key in stages if stages[key] == 'vertex']
        def batch(i):
            build_nonpoint(source, {key: 'vertex' for key in vertices[i::6]}, folder)
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(batch, range(6)))
        stamp = f'{TITLE} {CHAIN} {STAGES}\n'.encode()
        (folder / 'inputs.tsv').write_bytes(stamp)
        romfs_image.pack(folder, dest / 'bnd2.img')
        (dest / 'bnd2.json').write_bytes(index)


def main(bundle, table, dest):
    os.environ['DM_GAME'] = TITLE
    sys.path[:0] = [str(DM / 'tools'), str(DM / 'gfx/tools')]
    import shader_split
    base = table.read_bytes()
    if hashlib.sha256(base).hexdigest() != BASE:
        raise ValueError('Expected the 686-stage 1.0.3 map')
    keys = shader_split.uniq_keys(shader_split.bnd2_shaders(bundle.read_bytes(), 'SHADERS.BNDL'))
    missing = {k: v for k, v in keys.items() if k.encode() not in base}
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        profile = work / 'profiles' / TITLE
        profile.mkdir(parents=True)
        (profile / 'game.tsv').write_bytes((DM / 'games' / TITLE / 'game.tsv').read_bytes())
        rows, facts, _ = shader_split.write_packages(str(work / 'packages'), missing)
        if facts or len(rows) != 1468:
            raise ValueError('Unexpected shader inputs')
        (profile / 'shader_facts.tsv').touch()
        extra = ''.join('\t'.join(map(str, r)) + '\n' for r in rows)
        (profile / 'shader_map.tsv').write_text(base.decode().rstrip() + '\n' + extra)
        env = dict(os.environ, DM_GAMES_DIR=str(profile.parent), DM_GAMES_FIRST='1',
                   IOSOUT=str(work / 'ios'), DM_IOS_DEPLOYMENT_TARGET='16.1', DMSH_TARGETS='ios')
        subprocess.run([sys.executable, str(DM / 'gfx/tools/dmsh_build.py'),
                        str(work / 'packages'), str(work / 'cache'), *missing], env=env, check=True)
        export(work, {r[3]: r[2] for r in rows}, dest)


if __name__ == '__main__':
    main(*map(Path, sys.argv[1:]))
