"""Build the missing Pokkén 1.3.3 stages from a local, extracted NX directory.

Pass the retained app's GameResources/0100b3f000be2000/Resources directory
in an unsigned staging copy. Run before signing. The base map is read-only.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

DM = Path(__file__).resolve().parents[2]
TITLE = '0100B3F000BE2000'
CHAIN = '1deb92fd5515'
BASE = '6b4247cc5e985fcc131a64970b4e9667668bd2b0fbc466624f69f43be6767d7c'
STAGES = 'fb6b3ee1f690eb9ddae2627636d68d92fffa348351383fd0f9234f356dbb6785'


def build_nonpoint(image, stages, folder):
    """Keep point size only in the original entry. Retain the same argument layout."""
    from romfs_image import read_index
    records = read_index(image)
    flags = ['-target', 'air64-apple-ios16.1', '-std=metal3.0', '-fno-fast-math', '-fpreserve-invariance']
    with tempfile.TemporaryDirectory() as tmp, image.open('rb') as f:
        for key, stage in stages.items():
            if stage != 'vertex':
                continue
            directory, off, size = records[key + '_b.metal']
            f.seek(off)
            source = f.read(size)
            if directory or len(source) != size or source.count(b'[[point_size]]') != 1:
                raise ValueError('Unexpected point output in ' + key)
            metal = Path(tmp) / (key + '.metal')
            metal.write_bytes(source.replace(b'[[point_size]]', b'[[user(dm_unused_point_size)]]'))
            air = metal.with_suffix('.air')
            subprocess.run(['xcrun', '-sdk', 'iphoneos', 'metal', *flags, '-c', metal, '-o', air], check=True)
            subprocess.run(['xcrun', '-sdk', 'iphoneos', 'metallib', air,
                            '-o', folder / (key + '_b_np.metallib')], check=True)


def export(image, stages, folder, sources):
    from romfs_image import read_index
    digest = hashlib.sha256(json.dumps(stages, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    if digest != STAGES:
        raise ValueError('Unexpected DRP keys or stages')
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        out = Path(tmp)
        with image.open('rb') as f:
            for name, (directory, offset, size) in read_index(image).items():
                if (directory or not re.fullmatch(r'[0-9a-f]{16}_b[a-z]*\.(metallib|json)', name)
                        or name[:16] not in stages):
                    raise ValueError(f'Unexpected shader output {name!r}')
                f.seek(offset)
                data = f.read(size)
                if len(data) != size:
                    raise ValueError('Truncated shader image')
                if name.endswith('.json'):
                    meta = json.loads(data)
                    stage = {'vertex': 'vs', 'pixel': 'ps'}[stages[name[:16]]]
                    if (meta.get('key') != Path(name).stem or meta.get('chain') != CHAIN
                            or meta.get('stage') != stage):
                        raise ValueError(f'Wrong reflection for {name}')
                elif not data.startswith(b'MTLB'):
                    raise ValueError(f'Missing Metal library header in {name}')
                (out / name).write_bytes(data)
        for key in stages:
            for suffix in ['_b.json', '_b.metallib']:
                if not (out / (key + suffix)).is_file():
                    raise ValueError('Incomplete stage ' + key)
        build_nonpoint(sources, stages, out)
        (out / 'drp.json').write_text(json.dumps(stages, sort_keys=True))
        target = folder / ('b-' + CHAIN)
        if target.exists() or target.is_symlink():
            raise FileExistsError(target)
        out.rename(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('nx', type=Path)
    parser.add_argument('resources', type=Path)
    args = parser.parse_args()
    table = (args.resources / 'dm/shader_map.tsv').read_bytes()
    if hashlib.sha256(table).hexdigest() != BASE:
        raise ValueError('Expected the 166-stage Pokkén map')
    os.environ['DM_GAME'] = TITLE
    sys.path[:0] = [str(DM / 'tools'), str(DM / 'gfx/tools')]
    import drp
    import shader_split
    records = []
    for rel in ['font/font.drp', 'shader/effect.drp', 'shader/shader.drp']:
        with (args.nx / rel).open('rb') as stream:
            for name, data in drp.shader_members(stream, shader_split.oodle):
                records.extend(shader_split.glslc_shaders(data, f'dxrom/NX/{rel}#{name}'))
    keys = {k: v for k, v in shader_split.uniq_keys(records).items() if k.encode() not in table}
    if len(keys) != 35:
        raise ValueError('Unexpected shader inputs')
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        profile = work / 'profiles' / TITLE
        profile.mkdir(parents=True)
        (profile / 'game.tsv').write_bytes((DM / 'games' / TITLE / 'game.tsv').read_bytes())
        rows, facts, _ = shader_split.write_packages(str(work / 'packages'), keys)
        if facts:
            raise ValueError('Unexpected compute stages')
        (profile / 'shader_facts.tsv').touch()
        extra = ''.join('\t'.join(map(str, row)) + '\n' for row in rows)
        (profile / 'shader_map.tsv').write_text(table.decode().rstrip() + '\n' + extra)
        env = dict(os.environ, DM_GAMES_DIR=str(profile.parent), DM_GAMES_FIRST='1',
                   IOSOUT=str(work / 'ios'), DM_IOS_DEPLOYMENT_TARGET='16.1', DMSH_TARGETS='ios')
        subprocess.run([sys.executable, str(DM / 'gfx/tools/dmsh_build.py'),
                        str(work / 'packages'), str(work / 'cache'), *keys], env=env, check=True)
        export(work / 'ios' / f'b-{CHAIN}.img', {r[3]: r[2] for r in rows}, args.resources / 'msl',
               work / 'cache' / f'b-{CHAIN}.img')


if __name__ == '__main__':
    main()
