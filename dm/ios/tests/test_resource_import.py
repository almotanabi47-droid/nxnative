#!/usr/bin/env python3
"""Run the production data importer on complete/corrupt/hostile inboxes."""
from pathlib import Path
import hashlib
import json
import os
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ResourceImport(unittest.TestCase):
    def test_import_integrity_and_existing_data(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            harness = root / 'test.m'
            harness.write_text('''#include <unistd.h>
#include <errno.h>
#include <stdlib.h>
static ssize_t test_write(int fd,const void *buf,size_t bytes,off_t offset) {
    if(getenv("TT_TEST_SHADER_FULL")&&offset>0){errno=ENOSPC;return -1;}
    return pwrite(fd,buf,bytes,offset);
}
#define pwrite test_write
#import "ResourceImport.h"
#undef pwrite
int main(int argc,char **argv){@autoreleasepool{
    NSString *documents=[NSString stringWithUTF8String:argv[1]];
    NSMutableArray *r=[NSMutableArray new];
    if(argc>2){id tasks=[NSJSONSerialization JSONObjectWithData:[NSData dataWithContentsOfFile:[NSString stringWithUTF8String:argv[2]]] options:0 error:nil];
        [r addObjectsFromArray:TonTonSeedResourceImportTasks(documents,tasks)];}
    [r addObjectsFromArray:TonTonImportPendingResources(documents)];
    NSData *json=[NSJSONSerialization dataWithJSONObject:r options:0 error:nil];
    fwrite(json.bytes,1,json.length,stdout);
}}''')
            subprocess.run(['xcrun', 'clang', '-fobjc-arc', '-Wno-deprecated-declarations',
                            '-framework', 'Foundation', '-I', str(ROOT / 'LibraryApp/Sources'),
                            str(harness), '-o', str(root / 'test')], check=True)

            def run(case, mutate=lambda *_: None, env=None):
                documents = root / case
                inbox = documents / 'TonTonIncoming/test'
                inbox.mkdir(parents=True)
                chunks = []
                content = b''
                for i, data in enumerate([b'owned first chunk', bytes(range(256)) * 8192]):
                    digest = hashlib.sha256(data).hexdigest()
                    name = f'{i:04d}-{digest}.part'
                    (inbox / name).write_bytes(data)
                    chunks.append(dict(file=name, bytes=len(data), sha256=digest))
                    content += data
                manifest = dict(schema=1, game_id='sample', resource_name='game.zip', bytes=len(content),
                                sha256=hashlib.sha256(content).hexdigest(), chunks=chunks,
                                card=dict(name='Owned test game', version='1.2'))
                save = documents / 'Games/sample/UserData/save/main'
                save.parent.mkdir(parents=True)
                save.write_bytes(b'never change this save')
                mutate(documents, inbox, manifest)
                (inbox / 'ImportTask.json').write_text(json.dumps(manifest))
                result = json.loads(subprocess.check_output([str(root / 'test'), str(documents)], env=env))
                self.assertEqual(save.read_bytes(), b'never change this save')
                return documents, inbox, content, result

            docs, inbox, content, result = run('complete')
            self.assertEqual(result[0]['status'], 'imported')
            self.assertEqual((docs / 'Games/sample/Resources/game.zip').read_bytes(), content)
            self.assertEqual(json.loads((docs / 'Games/sample/GameCard.json').read_text())['version'], '1.2')
            self.assertEqual(len(list(inbox.glob('*.part'))), 2)  # inputs retained
            self.assertEqual(json.loads(subprocess.check_output([str(root / 'test'), str(docs)])), [])
            (inbox / 'ImportResult.json').unlink()
            self.assertEqual(json.loads(subprocess.check_output([str(root / 'test'), str(docs)]))[0]['status'], 'imported')

            def corrupt(documents, inbox, manifest):
                path = inbox / manifest['chunks'][1]['file']
                path.write_bytes(b'x' * path.stat().st_size)
            docs, inbox, _, result = run('corrupt', corrupt)
            self.assertEqual(result[0]['status'], 'failed')
            self.assertFalse((docs / 'Games/sample/Resources/game.zip').exists())
            self.assertEqual(list(inbox.glob('.assembling-*')), [])

            for key, value in [('game_id', '../escape'), ('resource_name', '../file.zip'),
                               ('resource_name', 'DmGame.framework'), ('bytes', 1), ('sha256', '0' * 64)]:
                _, _, _, result = run(f'invalid-{key}-{len(list(root.iterdir()))}',
                                       lambda d, i, m, k=key, v=value: m.update({k: v}))
                self.assertEqual(result[0]['status'], 'failed')

            def duplicate(d, i, m): m['chunks'][1] = m['chunks'][0]
            self.assertEqual(run('duplicate', duplicate)[3][0]['status'], 'failed')

            def symlink(d, i, m):
                path = i / m['chunks'][0]['file']
                outside = root / 'outside'
                outside.write_bytes(path.read_bytes())
                path.unlink()
                path.symlink_to(outside)
            self.assertEqual(run('symlink', symlink)[3][0]['status'], 'failed')

            def existing(d, i, m):
                path = d / 'Games/sample/Resources/game.zip'
                path.parent.mkdir()
                path.write_bytes(b'keep original resource')
            docs, _, _, result = run('existing', existing)
            self.assertEqual(result[0]['status'], 'failed')
            self.assertEqual((docs / 'Games/sample/Resources/game.zip').read_bytes(), b'keep original resource')

            shader_path = Path('Games/04003f40232de000/Resources/msl/b-5616dbb62ec3.img')

            def shader(d, i, m):
                m.update(resource_kind='shader_image', game_id='04003f40232de000',
                         resource_name=shader_path.name)

            docs, inbox, content, result = run('shader-image', shader)
            self.assertEqual(result[0]['status'], 'imported')
            self.assertEqual((docs / shader_path).read_bytes(), content)
            self.assertFalse((docs / shader_path.parent.parent / shader_path.name).exists())
            self.assertFalse((docs / 'Games/04003f40232de000/UserData').exists())
            self.assertEqual(result[0]['incrementally_reclaimed_bytes'], len(content))
            self.assertFalse(list(inbox.glob('*.part')))

            def shader_interrupted(d, i, m):
                shader(d, i, m)
                first, second = [i / part['file'] for part in m['chunks']]
                (i / ('.shader-prefix-' + m['sha256'])).write_bytes(first.read_bytes() + second.read_bytes()[:500])
                first.unlink()  # First part was verified, synced and reclaimed before interruption.

            docs, inbox, content, result = run('shader-image-interrupted', shader_interrupted)
            self.assertEqual(result[0]['status'], 'imported')
            self.assertEqual((docs / shader_path).read_bytes(), content)
            self.assertFalse(list(inbox.glob('*.part')))

            import os
            docs, inbox, content, result = run('shader-full', shader, dict(os.environ, TT_TEST_SHADER_FULL='1'))
            self.assertEqual(result[0]['code'], 'insufficient_storage')
            self.assertEqual(result[0]['required_free_bytes'], (256 << 20) + (2 << 20))
            self.assertEqual(len(list(inbox.glob('*.part'))), 1)
            self.assertFalse((docs / shader_path).exists())
            retried = json.loads(subprocess.check_output([str(root / 'test'), str(docs)]))
            self.assertEqual(retried[0]['status'], 'imported')
            self.assertEqual((docs / shader_path).read_bytes(), content)
            self.assertFalse(list(inbox.glob('*.part')))

            def shader_corrupt(d, i, m):
                shader(d, i, m)
                corrupt(d, i, m)

            docs, inbox, _, result = run('shader-image-corrupt', shader_corrupt)
            self.assertEqual(result[0]['status'], 'failed')
            self.assertFalse((docs / shader_path).exists())
            manifest = json.loads((inbox / 'ImportTask.json').read_text())
            self.assertEqual((inbox / ('.shader-prefix-' + manifest['sha256'])).read_bytes(), b'owned first chunk')
            self.assertTrue((inbox / manifest['chunks'][1]['file']).is_file())

            def shader_link(d, i, m):
                shader(d, i, m)
                path = d / shader_path.parent
                path.parent.mkdir(parents=True)
                outside = d / 'outside'
                outside.mkdir()
                path.symlink_to(outside, target_is_directory=True)

            docs, _, _, result = run('shader-image-link', shader_link)
            self.assertEqual(result[0]['status'], 'failed')
            self.assertFalse((docs / 'outside' / shader_path.name).exists())

            def shader_invalid(d, i, m):
                shader(d, i, m)
                m['resource_name'] = 'romfs.img'

            self.assertEqual(run('shader-image-invalid', shader_invalid)[3][0]['status'], 'failed')

            def empty_romfs(d, i, m):
                m.update(resource_name='romfs.img', replace_empty_placeholder=True)
                path = d / 'Games/sample/Resources/romfs.img'
                path.parent.mkdir()
                path.touch()
            docs, _, content, result = run('empty-romfs-explicit', empty_romfs)
            self.assertEqual(result[0]['status'], 'imported')
            self.assertEqual((docs / 'Games/sample/Resources/romfs.img').read_bytes(), content)
            retained = docs / 'Games/sample/Resources' / result[0]['retained_empty_placeholder']
            self.assertTrue(retained.is_file())
            self.assertEqual(retained.read_bytes(), b'')

            def empty_without_opt_in(d, i, m):
                empty_romfs(d, i, m)
                m.pop('replace_empty_placeholder')
            docs, _, _, result = run('empty-romfs-default', empty_without_opt_in)
            self.assertEqual(result[0]['status'], 'failed')
            self.assertEqual((docs / 'Games/sample/Resources/romfs.img').read_bytes(), b'')

            def corrupt_empty(d, i, m):
                empty_romfs(d, i, m)
                corrupt(d, i, m)
            docs, _, _, result = run('corrupt-empty-romfs', corrupt_empty)
            self.assertEqual(result[0]['status'], 'failed')
            self.assertEqual((docs / 'Games/sample/Resources/romfs.img').read_bytes(), b'')
            self.assertEqual(list((docs / 'Games/sample/Resources').glob('*.empty-before-import-*')), [])

            def nonempty_opt_in(d, i, m):
                empty_romfs(d, i, m)
                (d / 'Games/sample/Resources/romfs.img').write_bytes(b'original game')
            docs, _, _, result = run('nonempty-romfs-opt-in', nonempty_opt_in)
            self.assertEqual(result[0]['status'], 'failed')
            self.assertEqual((docs / 'Games/sample/Resources/romfs.img').read_bytes(), b'original game')

            def linked_empty(d, i, m):
                empty_romfs(d, i, m)
                path = d / 'Games/sample/Resources/romfs.img'
                outside = root / 'empty-outside'
                outside.touch()
                path.unlink()
                path.symlink_to(outside)
            docs, _, _, result = run('linked-empty-romfs', linked_empty)
            self.assertEqual(result[0]['status'], 'failed')
            self.assertTrue((docs / 'Games/sample/Resources/romfs.img').is_symlink())

            # Metadata delivered in the app bundle needs no external write into
            # another app's sandbox. Only existing transfer directories qualify.
            docs, inbox, content, _ = run('seed-task')
            manifest = json.loads((inbox / 'ImportTask.json').read_text())
            (inbox / 'ImportTask.json').unlink()
            (inbox / 'ImportResult.json').unlink()
            seed = root / 'bundled-tasks.json'
            seed.write_text(json.dumps([dict(inbox='test', manifest=manifest)]))
            result = json.loads(subprocess.check_output([str(root / 'test'), str(docs), str(seed)]))
            self.assertEqual(result[0]['status'], 'imported')
            self.assertEqual((docs / 'Games/sample/Resources/game.zip').read_bytes(), content)
            original = (inbox / 'ImportTask.json').read_bytes()
            seed.write_text(json.dumps([dict(inbox='test', manifest={'schema': 'invalid'})]))
            self.assertEqual(json.loads(subprocess.check_output([str(root / 'test'), str(docs), str(seed)])), [])
            self.assertEqual((inbox / 'ImportTask.json').read_bytes(), original)
            for name in ['../escape', '/outside', 'test/child']:
                seed.write_text(json.dumps([dict(inbox=name, manifest=manifest)]))
                result = json.loads(subprocess.check_output([str(root / 'test'), str(docs), str(seed)]))
                self.assertEqual(result[0]['status'], 'failed')
            (docs / 'TonTonIncoming/link').symlink_to(inbox, target_is_directory=True)
            seed.write_text(json.dumps([dict(inbox='link', manifest=manifest)]))
            result = json.loads(subprocess.check_output([str(root / 'test'), str(docs), str(seed)]))
            self.assertEqual(result[0]['status'], 'failed')
            seed.write_text(json.dumps([dict(inbox='missing', manifest=manifest)]))
            self.assertEqual(json.loads(subprocess.check_output([str(root / 'test'), str(docs), str(seed)])), [])
            self.assertFalse((docs / 'TonTonIncoming/missing').exists())


if __name__ == '__main__': unittest.main()
