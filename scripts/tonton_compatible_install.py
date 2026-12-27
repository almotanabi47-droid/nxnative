#!/usr/bin/env python3
"""Sign an in-place update of an existing TonTon library and install it via the local device bridge."""
import argparse
import base64
import datetime
import fcntl
import gzip
import hashlib
import http.client
import json
from pathlib import Path, PurePosixPath
import plistlib
import re
import secrets
import shlex
import shutil
import stat
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import zipfile

from build_tonton_ios import binary_minima, say, version

BUNDLE_PATH = re.compile(r'/var/containers/Bundle/Application/[A-Fa-f0-9-]+/[^/]+\.app')
DATA_PATH = re.compile(r'/var/mobile/Containers/Data/Application/[A-Fa-f0-9-]+')
CACHE = '/var/mobile/Library/Caches/ios-mcp-uploads/'
Q = shlex.quote


def check(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    with open(path, 'rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def command(*args):
    return subprocess.check_output(args, stderr=subprocess.PIPE)


class Bridge:
    def __init__(self, host):
        url = urllib.parse.urlsplit(host)
        if (url.scheme != 'http' or not url.hostname or url.username or url.path.strip('/')
                or url.query or url.fragment or url.password):
            raise ValueError('Expected an HTTP device bridge address')
        # The trusted USB/Wi-Fi device service is local only.
        import ipaddress
        address = ipaddress.ip_address(url.hostname)
        check(address.is_loopback or address in ipaddress.ip_network('192.168.0.0/16')
              or address in ipaddress.ip_network('10.0.0.0/8')
              or address in ipaddress.ip_network('172.16.0.0/12'), 'Use the device bridge on the local network')
        self.host, self.port, self.base = url.hostname, url.port or 8090, host.rstrip('/')

    def call(self, name, arguments, timeout=35):
        params = dict(name=name, arguments=arguments)
        request = urllib.request.Request(self.base + '/mcp', json.dumps(
            dict(jsonrpc='2.0', id=secrets.randbelow(1 << 30), method='tools/call', params=params)).encode(),
            {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream'})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            message = json.load(response)
        result = message.get('result', {})
        if message.get('error') or result.get('isError'):
            raise RuntimeError(f'Device bridge {name}: {str(message)[:600]}')
        if result.get('structuredContent') is not None:
            return result['structuredContent']
        # Older bridge builds return a plain acknowledgement for actions such
        # as kill_app, despite returning JSON for query tools.
        raw = result['content'][0]['text']
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return raw

    def run(self, script):
        answer = self.call('run_command', dict(command=script, timeout=25))
        check(answer['exitCode'] == 0, 'Device verification command failed')
        return answer['output'].strip()

    def job(self, operation, cache_file, timeout=900):
        """Long operations run outside the bridge's per-request shell timeout."""
        marker = cache_file + '.status'
        log = cache_file + '.log'
        script = f'( {operation} ) >{Q(log)} 2>&1; code=$?; printf "%s\\n" "$code" > {Q(marker)}'
        self.run('nohup sh -c ' + Q(script) + ' </dev/null >/dev/null 2>&1 &')
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            code = self.run(f'if test -s {Q(marker)}; then cat {Q(marker)}; fi')
            if code:
                check(code == '0', 'Device staging job failed: ' + self.run(f'tail -8 {Q(log)}'))
                return self.run(f'tail -8 {Q(log)}')
            time.sleep(3)
        raise TimeoutError('Device staging job is still running; check the bridge before retrying')

    def upload(self, file, work):
        # Bound memory and retain the reassembled upload on this run's nonce.
        # Confirm an existing checkpoint is bound to the same device and bytes.
        digest = sha(file)
        receipt = work / (file.name + '.upload.json')
        row = json.loads(receipt.read_text()) if receipt.is_file() else {}
        if row and (row['bridge'], row['sha256']) != (self.base, digest):
            raise ValueError(f'Upload checkpoint does not match {file}')
        path = row.get('path')
        if not path:
            path = self.send(b'\n')
            self.run('truncate -s 0 ' + Q(path))
            receipt.write_text(json.dumps(dict(bridge=self.base, sha256=digest, path=path)))
        check(path.startswith(CACHE) and re.fullmatch(r'[A-Za-z0-9_.-]+', path.removeprefix(CACHE)),
              'Invalid staging checkpoint path')
        done = int(self.run(f'test -f {Q(path)} && test ! -L {Q(path)} && stat -c %s {Q(path)}'))
        check(0 <= done <= file.stat().st_size, 'Invalid staged length')
        # Verify the retained prefix before appending anything.
        if done:
            h = hashlib.sha256()
            with file.open('rb') as stream:
                left = done
                while left:
                    block = stream.read(min(left, 8 << 20))
                    h.update(block)
                    left -= len(block)
            remote = self.job('sha256sum < ' + Q(path), self.send(b'\n')).split()[0]
            check(h.hexdigest() == remote, 'Retained upload prefix does not match the local file')
        with file.open('rb') as stream:
            stream.seek(done)
            while block := stream.read(16 << 20):
                piece = self.send(block)
                check(self.run(f'sha256sum < {Q(piece)}').split()[0] == hashlib.sha256(block).hexdigest(),
                      'Uploaded block does not match')
                self.run(f'test "$(stat -c %s {Q(path)})" = {done} && cat {Q(piece)} >> {Q(path)} && rm -- {Q(piece)}')
                done += len(block)
        check(self.job('sha256sum < ' + Q(path), self.send(b'\n')).split()[0] == digest,
              'Complete staged upload does not match')
        return path

    def send(self, data):
        connection = http.client.HTTPConnection(self.host, self.port, timeout=90)
        try:
            connection.request('POST', '/upload_file', data, headers={
                'X-Filename': 'tonton-compat-' + secrets.token_hex(16) + '.part',
                'Content-Type': 'application/octet-stream'})
            response = connection.getresponse()
            info = json.loads(response.read())
            check(response.status == 200 and info['size'] == len(data), 'Device rejected the upload')
            path = info['path']
            check(path.startswith(CACHE) and re.fullmatch(r'[A-Za-z0-9_.-]+', path.removeprefix(CACHE)),
                  'Bridge did not return an owned cache file')
            return path
        finally:
            connection.close()


def load_config(path):
    conf = json.loads(Path(path).read_text())
    for key in ('baseline_ipa', 'provisioning_profile', 'bundle_id', 'device_udid', 'app_version'):
        check(isinstance(conf.get(key), str) and conf[key], f'Missing configuration: {key}')
    check(re.fullmatch(r'[A-Za-z0-9.-]+', conf['bundle_id']), 'Invalid bundle identifier')
    check(re.fullmatch(r'[0-9]+(?:\.[0-9]+){0,3}', conf['app_version']), 'Invalid app version')
    check(isinstance(conf.get('bridge'), str), 'Missing configuration: bridge')
    return conf


def preflight(conf, minimum, legacy_target=None):
    with zipfile.ZipFile(conf['baseline_ipa']) as arc:
        _, info = inspect_app(arc)
    check(info['CFBundleIdentifier'] == conf['bundle_id'] and version(info['MinimumOSVersion']) <= version(minimum),
          'Choose a signed TonTon baseline for this bundle and OS')
    check(version(conf['app_version']) > version(info['CFBundleVersion']), 'Update requires a newer CFBundleVersion')
    check(Path(conf['provisioning_profile']).is_file(), 'Provisioning profile does not exist')
    bridge = Bridge(conf['bridge'])
    live = verify_device(bridge, conf)
    check(live['version'] == info['CFBundleVersion'], 'The selected IPA is not the version installed on the device')
    if legacy_target == 'm2':
        check(bridge.run('sysctl -n hw.machine') == 'iPad14,6',
              'The M2 compatibility audit currently covers iPad14,6; select the verified device')


def signing_credentials(app, conf):
    profile_file = Path(conf['provisioning_profile'])
    profile = plistlib.loads(command('security', 'cms', '-D', '-i', str(profile_file)))
    team, = profile['TeamIdentifier']
    check(profile['ExpirationDate'] > datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
          and conf['device_udid'] in profile.get('ProvisionedDevices', []), 'Signing profile is expired or does not cover the device')
    old = plistlib.loads(command('codesign', '-d', '--entitlements', ':-', str(app)))
    allowed = profile['Entitlements']
    # Preserve the signed app identity, keychain, CloudKit and all existing capabilities.
    identity = team + '.' + conf['bundle_id']
    check(old.get('application-identifier') == identity == allowed.get('application-identifier')
          and old.get('com.apple.developer.team-identifier') == team, 'Profile would change the installed app identity')
    import fnmatch
    for key, value in old.items():
        expected = allowed.get(key)
        ok = value == expected
        if isinstance(value, list) and isinstance(expected, list):
            ok = all(any(x == p or (isinstance(x, str) and isinstance(p, str) and fnmatch.fnmatchcase(x, p))
                         for p in expected) for x in value)
        elif isinstance(value, str) and isinstance(expected, list):
            ok = value in expected
        elif isinstance(value, list) and expected == '*':
            ok = all(isinstance(item, str) for item in value)
        elif isinstance(value, str) and isinstance(expected, str):
            ok |= fnmatch.fnmatchcase(value, expected)
        check(ok, f'The provisioning profile does not preserve {key}')
    identities = command('security', 'find-identity', '-v', '-p', 'codesigning').decode()
    fingerprints = [hashlib.sha1(cert).hexdigest().upper() for cert in profile['DeveloperCertificates']]
    eligible = [fingerprint for fingerprint in fingerprints if fingerprint in identities]
    check(eligible, 'No valid local signing identity matches the provisioning profile')
    return profile_file, old, eligible[0]


def inspect_app(archive):
    entries = archive.namelist()
    check(len(entries) == len(set(entries)), 'IPA contains duplicate entries')
    infos = [n for n in entries if re.fullmatch(r'Payload/[^/]+\.app/Info.plist', n)]
    check(len(infos) == 1, 'Expected one IPA app bundle')
    prefix = infos[0].removesuffix('Info.plist')
    for entry in archive.infolist():
        p = PurePosixPath(entry.filename)
        check(not p.is_absolute() and '..' not in p.parts and not stat.S_ISLNK(entry.external_attr >> 16),
              'IPA contains an unsafe path')
    return prefix, plistlib.loads(archive.read(infos[0]))


def gl_entries(table):
    entries = {}
    for line in table.splitlines():
        if not line or line.startswith(b'#'):
            continue
        fields = line.split(b'\t')
        check(len(fields) >= 3 and re.fullmatch(b'[0-9a-f]{16}', fields[0])
              and fields[1] in (b'vert', b'frag') and fields[0] not in entries,
              'Invalid GL shader table')
        entries[fields[0]] = tuple(fields[1:3])
    check(entries, 'Empty GL shader table')
    return entries


def verify_gl_exports(entries, binary):
    check(binary.startswith(b'MTLB') and all(
        b'gl_' + key + b'_' + stage[:1] + b'\0' in binary for key, (stage, _) in entries.items()),
        'The GL library does not export all listed stages')


def stage_gl_extension(app, title, directory):
    """Extend an existing GL table without changing any previously bound shader."""
    check(re.fullmatch('[0-9A-F]{16}', title), 'Invalid GL title')
    dest = app / 'GameResources' / title.lower() / 'Resources/msl/gl'
    check(not (dest / 'gl_build.json').exists(), 'A stamped GL bundle requires a full rebuild')
    table, library = 'gl_shaders.tsv', 'gl_shaders.metallib'
    before = gl_entries((dest / table).read_bytes())
    after = gl_entries((directory / table).read_bytes())
    check(before.items() < after.items(), 'GL extension must preserve existing shader reflection')
    binary = (directory / library).read_bytes()
    verify_gl_exports(after, binary)
    check(all((dest / name).is_file() and not (dest / name).is_symlink()
              for name in (table, library)), 'No existing GL component')
    shutil.copyfile(directory / table, dest / table)
    (dest / library).write_bytes(binary)
    return dest / table, dest / library


def verify_bundled_gl(archive, prefix, manifest):
    """A retained GL-only program uses the original signed table, with no NVN layer."""
    title = manifest['title_id']
    check(re.fullmatch('[0-9A-F]{16}', title) and manifest.get('graphics_api') == 'gl',
          'Expected a retained GL-only program')
    path = prefix + 'GameResources/' + title.lower() + '/Resources/msl/gl/'
    stamp = json.loads(archive.read(path + 'gl_build.json'))
    table = archive.read(path + 'gl_shaders.tsv')
    library = archive.read(path + 'gl_shaders.metallib')
    check(stamp.get('game_id') == title and stamp.get('graphics_api') == 'gl'
          and stamp.get('unresolved_source_count') == 0 and stamp.get('shader_count') == len(gl_entries(table))
          and stamp.get('table_sha256') == hashlib.sha256(table).hexdigest()
          and stamp.get('library_sha256') == hashlib.sha256(library).hexdigest(),
          'Bundled GL identity or contents do not match')


def verify_storm_resources(archive, prefix, manifest, framework):
    """Keep the mixed GL/NVN host paired with its original program and both libraries."""
    title = '010020100CF62000'
    chain = 'b-a3a5cfdab59c'
    name = 'DmGame' + title + '.framework'
    check(manifest.get('title_id') == title and manifest.get('chain') == chain
          and manifest.get('framework') == name and manifest.get('package_version') == 'v1'
          and manifest.get('modules') == ['main', 'subsdk0', 'sdk'], 'Unexpected Storm 4 build')
    original = prefix + 'Frameworks/' + name + '/'
    prior = json.loads(archive.read(original + 'game.manifest.json'))
    check(all(prior.get(k) == manifest.get(k) for k in
              ('title_id', 'chain', 'package_version', 'modules', 'loader', 'tonton_host_abi')),
          'Storm 4 baseline mismatch')
    for module in manifest['modules']:
        for table in ('fixups', 'gates', 'cuts', 'obs'):
            rel = f'dm/{module}.{table}.tsv'
            check(archive.read(original + rel) == (framework / rel).read_bytes(), 'Storm 4 module table changed')
    root = prefix + 'GameResources/' + title.lower() + '/Resources/msl/'
    inputs = archive.read(root + chain + '/inputs.tsv').splitlines()
    check(b'game\t010020100CF62000' in inputs and b'inputs\t0a9000489410' in inputs,
          'Storm 4 NVN input mismatch')
    entries = gl_entries(archive.read(root + 'gl/gl_shaders.tsv'))
    verify_gl_exports(entries, archive.read(root + 'gl/gl_shaders.metallib'))


def stage_signed_update(framework, conf, work, minimum, *, gl_extensions=None):
    baseline = Path(conf['baseline_ipa'])
    source = work / 'signed-app'
    source.mkdir(exist_ok=True)
    with zipfile.ZipFile(baseline) as arc:
        prefix, original = inspect_app(arc)
        check(original['CFBundleIdentifier'] == conf['bundle_id'], 'Baseline has a different app identity')
        check(version(original['MinimumOSVersion']) <= version(minimum), 'Baseline does not support selected iOS')
        check(version(conf['app_version']) > version(original['CFBundleVersion']), 'Update requires a newer CFBundleVersion')
        app = source / prefix
        if app.exists():
            shutil.rmtree(app)
        # ditto preserves the permissions of nested signed code.
        command('ditto', '-x', '-k', str(baseline), str(source))
        profile, entitlements, identity = signing_credentials(app, conf)
        manifest = json.loads((framework / 'game.manifest.json').read_text())
        dest = app / 'Frameworks' / framework.name
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(framework, dest)
        extra = []
        for title, directory in (gl_extensions or {}).items():
            extra.extend(stage_gl_extension(app, title, directory))
        if manifest.get('title_id') == '0100B3F000BE2000' and manifest.get('chain') == 'b-a3a5cfdab59c':
            extra.extend(stage_pokken_stages(arc, prefix, manifest, app, conf.get('pokken_nx')))
        if manifest.get('title_id') == '010029B0118E8000':
            extra.extend(stage_nfs(arc, prefix, manifest, app, conf.get('nfs_bundle')))
        old_info = app / 'Info.plist'
        old_info.write_bytes(plistlib.dumps(dict(original, CFBundleVersion=conf['app_version'])))
        shutil.copy2(profile, app / 'embedded.mobileprovision')
        ent = work / 'preserved-entitlements.plist'
        ent.write_bytes(plistlib.dumps(entitlements))
        command('codesign', '--force', '--sign', identity, '--timestamp=none', str(dest))
        command('codesign', '--force', '--sign', identity, '--timestamp=none', '--entitlements', str(ent), str(app))
        command('codesign', '--verify', '--strict', '--deep', str(app))
        actual = plistlib.loads(command('codesign', '-d', '--entitlements', ':-', str(app)))
        check(actual == entitlements, 'Signed update changed the original entitlements')
        with (dest / 'DmGame').open('rb') as f:
            check([version(v) for v in binary_minima(f)] == [version(minimum)],
                  'Signed framework minimum changed')
        # The other framework files and immutable resources remain in the baseline archive.
        mutable = (app / original['CFBundleExecutable'], old_info, app / 'embedded.mobileprovision',
                   *sorted((app / '_CodeSignature').rglob('*')), *sorted(dest.rglob('*')), *extra)
        delta = work / 'signed-library-update.zip'
        changed = {}
        with zipfile.ZipFile(delta, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=3) as out:
            for path in mutable:
                if path.is_file():
                    name = path.relative_to(source).as_posix()
                    check(re.fullmatch(r'[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*', name), 'Invalid update member')
                    changed[name] = sha(path)
                    out.write(path, name)
        old_members = [n for n in arc.namelist() if n.startswith(prefix + 'Frameworks/' + framework.name + '/')
                       and not n.endswith('/')]
        remove = sorted(set(old_members) - changed.keys())
        check(all(re.fullmatch(r'[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*', n) for n in remove), 'Invalid obsolete member')
    return delta, changed, remove, prefix, original, manifest


def verify_device(bridge, conf):
    app = bridge.call('get_app_info', {'bundle_id': conf['bundle_id']})
    check(BUNDLE_PATH.fullmatch(app['bundle_path']) and DATA_PATH.fullmatch(app['data_container']),
          'Could not verify the installed app and data container')
    return app


def save_fingerprint(bridge, games):
    # Digest relative paths and save contents on the device. Save files never leave it.
    cmd = f"""set -euo pipefail
cd {Q(games)}
find . -type f -ipath '*/userdata/save*/*' -exec sha256sum -- {{}} + | LC_ALL=C sort | sha256sum
"""
    return bridge.job('bash -c ' + Q(cmd), bridge.send(b'\n')).split()[0]


def relocated_shader_env(contents, title, old_container, new_container):
    # Only rewrite a game's standard resource overrides. Preserve user paths,
    # whitespace, line endings and custom overlay search lists.
    for key, resource in ((b'DM_MSL_DIR', b'msl'), (b'DM_NVN_SHMAP', b'dm/shader_map.tsv'),
                          (b'DM_ROMFS_OVERLAY', b'romfs-overlay')):
        suffix = b'/Documents/Games/' + title.encode('ascii') + b'/Resources/' + resource
        old_path = old_container.encode('ascii') + suffix
        new_path = new_container.encode('ascii') + suffix
        pattern = rb'(?m)^([ \t]*' + key + rb'=)' + re.escape(old_path) + rb'([ \t]*\r?)$'
        contents = re.sub(pattern, lambda m, path=new_path: m[1] + path + m[2], contents)
    return contents


def repair_stale_shader_env(bridge, contents, title, container):
    # A device may have skipped a repair during an earlier install. Only
    # consider standard overrides for this slot in a vanished iOS container.
    pattern = (rb'(?m)^[ \t]*(?:DM_MSL_DIR|DM_NVN_SHMAP|DM_ROMFS_OVERLAY)='
               rb'(/var/mobile/Containers/Data/Application/'
               rb'[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12})/')
    for raw in sorted(set(re.findall(pattern, contents))):
        old = raw.decode('ascii')
        if old == container:
            continue
        updated = relocated_shader_env(contents, title, old, container)
        if updated != contents and bridge.run(
                f'if test ! -e {Q(old)} && test ! -L {Q(old)}; then echo missing; fi') == 'missing':
            contents = updated
    return contents


def repair_relocated_shader_envs(bridge, old_container, new_container, titles=None):
    check(DATA_PATH.fullmatch(old_container) and DATA_PATH.fullmatch(new_container)
          and old_container != new_container, 'Expected distinct verified app containers')
    games = new_container + '/Documents/Games'
    bridge.run(f'test ! -e {Q(old_container)} && test ! -L {Q(old_container)} && test ! -L {Q(games)}')
    if titles is None:
        catalog = bridge.run(f'find {Q(games)} -mindepth 3 -maxdepth 3 -type f -path "*/UserData/env.txt" -print')
        titles = re.findall(r'^' + re.escape(games) + r'/([0-9a-f]{16})/UserData/env\.txt$', catalog, re.M)
    updated = []
    for title in titles:
        if not re.fullmatch(r'[0-9a-f]{16}', title):
            continue
        slot = games + '/' + title
        env_file = slot + '/UserData/env.txt'
        data = bridge.run(f'''if test -d {Q(slot)} && test ! -L {Q(slot)} &&
            test ! -L {Q(slot + '/UserData')} && test -f {Q(env_file)} && test ! -L {Q(env_file)} &&
            test -d {Q(slot + '/Resources/msl')} && test -s {Q(slot + '/Resources/dm/shader_map.tsv')} &&
            test "$(stat -c %s {Q(env_file)})" -le 65536; then
            base64 -- {Q(env_file)}
        fi''')
        original = base64.b64decode(data)
        new = relocated_shader_env(original, title, old_container, new_container)
        new = repair_stale_shader_env(bridge, new, title, new_container)
        if new == original:
            continue
        piece = bridge.send(new)
        old_sha = hashlib.sha256(original).hexdigest()
        new_sha = hashlib.sha256(new).hexdigest()
        bridge.run(f'''set -eu
            test ! -L {Q(env_file)}
            test "$(sha256sum -- {Q(env_file)} | cut -d ' ' -f 1)" = {old_sha}
            test "$(sha256sum < {Q(piece)} | cut -d ' ' -f 1)" = {new_sha}
            chown --reference={Q(env_file)} {Q(piece)}
            chmod --reference={Q(env_file)} {Q(piece)}
            mv {Q(piece)} {Q(env_file)}
            test "$(sha256sum -- {Q(env_file)} | cut -d ' ' -f 1)" = {new_sha}''')
        updated.append(title)
    return updated


def cached_baseline(bridge, conf, work):
    if not conf.get('baseline_device_ipa'):
        return bridge.upload(Path(conf['baseline_ipa']), work)
    remote = conf['baseline_device_ipa']
    check(re.fullmatch(re.escape(CACHE) + r'[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*', remote)
          and not {'.', '..'}.intersection(PurePosixPath(remote).parts), 'Invalid retained archive path')
    digest = sha(Path(conf['baseline_ipa']))
    observed = bridge.job(f'test -f {Q(remote)} && test ! -L {Q(remote)} && sha256sum < {Q(remote)}',
                          bridge.send(b'\n')).split()[0]
    pin = conf.get('repacked_baseline') or conf.get('retained_kart', {}).get('repacked_baseline')
    if observed != digest and pin:
        # Reassembling the same delta on macOS and iPadOS writes different ZIP
        # timestamps and ownership fields. Pin both archive hashes and check
        # the full member catalogue before reusing the retained on-device base.
        check(pin == dict(local=digest, device=observed), 'Repacked archive is not the audited baseline')
        with zipfile.ZipFile(conf['baseline_ipa']) as arc:
            rows = [f'{i.file_size} {i.CRC:08x} {i.filename}\n' for i in arc.infolist()]
        catalogue = hashlib.sha256(''.join(sorted(rows)).encode()).hexdigest()
        # Entries may contain spaces. Only normalize the columns before the path.
        listing = f"unzip -v {Q(remote)} | sed -nE 's/^ *([0-9]+) +[^ ]+ +[^ ]+ +[^ ]+ +[^ ]+ +[^ ]+ +([0-9a-f]{{8}}) +(.+)$/\\1 \\2 \\3/p'"
        check(bridge.job("bash -o pipefail -c " + Q(listing + ' | LC_ALL=C sort | sha256sum'),
                         bridge.send(b'\n')).split()[0] == catalogue,
              'Retained archive member catalogue differs')
    else:
        check(observed == digest, 'Retained archive differs from signed baseline')
    return remote


def reassemble(bridge, signed, conf, work):
    delta, changed, remove, prefix, original, manifest = signed
    remote = bridge.upload(delta, work)
    baseline = cached_baseline(bridge, conf, work)
    candidate = remote + '.new.ipa'
    directory = remote + '.unzip'
    checks = '\n'.join(f'test "$(unzip -p {Q(candidate)} {Q(n)} | sha256sum | cut -d " " -f1)" = {digest}'
                       for n, digest in changed.items())
    ready = work / 'candidate.json'
    if ready.is_file():
        previous = json.loads(ready.read_text())
        if previous == dict(path=candidate, delta_sha256=sha(delta)):
            bridge.job('set -eu\n' + checks, bridge.send(b'\n'))
            return candidate
    cleanup = 'zip -q -d ' + Q(candidate) + ' ' + ' '.join(map(Q, remove)) if remove else ':'
    names = ' '.join(map(Q, changed))
    # Reuse the retained IPA on-device. Never resend another title's data.
    script = f"""set -eu
umask 077
test ! -e {Q(candidate)}
mkdir -p {Q(directory)}
cd {Q(directory)}
unzip -qo {Q(remote)}
zip -q -6 {Q(baseline)} {names} --out {Q(candidate)}
{cleanup}
unzip -tq {Q(candidate)}
{checks}
"""
    remote_script = bridge.send(script.encode())
    bridge.job('sh ' + Q(remote_script), bridge.send(b'\n'))
    ready.write_text(json.dumps(dict(path=candidate, delta_sha256=sha(delta))) + '\n')
    return candidate


LINK_MAP = '3337d72f8d665d0df8c249de5cfac7da88218d5a1afd1c2e087d4c1cd5aea74e'


ZA_TABLES = {
    'shader_map.tsv': '18ccb34bb7d35b9593131ce356e01810dab3fc9f29f10b88185cd60bff8f2b52',
    'c1_full.tsv': '6514b0175e3277d6066854491a2f334f981709f5d0bb3fc803780a2a873045ed',
    'cb_extent.tsv': 'ca81afc1947c61ababc133fb20842e0b9b9496067542312421ed2b746d700fb2',
}


def verify_za_resources(bridge, target, manifest, framework):
    """Only replace the engine for the audited 2.0.2 handheld resource set."""
    check(manifest.get('title_id') == '0100F43008C44000' and manifest.get('min_os') == '16.1'
          and manifest.get('package_version') == 'v393216' and manifest.get('chain') == 'b-38be749279d0'
          and manifest.get('framework') == 'DmGame0100F43008C44000.framework'
          and manifest.get('modules') == ['main', 'sdk'] and manifest.get('display_version') == '2.0.2',
          'Unexpected Z-A build')
    folder = target + '/msl/b-38be749279d0'
    rows = bridge.run('cat ' + Q(folder + '/inputs.tsv')).splitlines()
    check('game\t0100F43008C44000' in rows and 'inputs\tbbc470421a6e' in rows, 'Z-A shader input mismatch')
    check(bridge.run('stat -c %s ' + Q(folder + '.img')) == '2226846259', 'Z-A shader image mismatch')
    tables = dict(ZA_TABLES)
    for module in manifest['modules']:
        for suffix in ('fixups', 'gates', 'obs', 'cuts'):
            name = f'{module}.{suffix}.tsv'
            tables[name] = sha(framework / 'dm' / name)
    for name, expected in tables.items():
        path = target + '/dm/' + name
        check(link_file_digest(bridge, path) == expected, 'Z-A table mismatch: ' + name)


def verify_nfs_base(archive, prefix, manifest, app):
    title = '010029B0118E8000'
    check(manifest.get('title_id') == title and manifest.get('min_os') == '16.1'
          and manifest.get('package_version') == 'v196608' and manifest.get('chain') == 'b-a3a5cfdab59c'
          and manifest.get('framework') == f'DmGame{title}.framework'
          and manifest.get('modules') == ['main', 'subsdk1', 'sdk'], 'Unexpected Hot Pursuit build')
    rel = f'GameResources/{title.lower()}/Resources/'
    root = app / rel
    table = archive.read(prefix + rel + 'dm/shader_map.tsv')
    check(hashlib.sha256(table).hexdigest() == '17136808c1045cc81bde8b664af267fb7dd5a0da571b99d678fe50d66ad6ffb1'
          and (root / 'dm/shader_map.tsv').read_bytes() == table, 'Hot Pursuit base map mismatch')
    stamp = archive.read(prefix + rel + 'msl/b-a3a5cfdab59c/inputs.tsv')
    check(hashlib.sha256(stamp).hexdigest() == '2b410f0f08200adcc118ee063ca1842979a30d651ed97805dfa0d29bbf8f9b05'
          and (root / 'msl/b-a3a5cfdab59c/inputs.tsv').read_bytes() == stamp, 'Hot Pursuit base inputs mismatch')
    return root


def verify_nfs_image(folder):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'dm/tools'))
    try:
        from romfs_image import read_index
    finally:
        sys.path.pop(0)
    index, image = folder / 'bnd2.json', folder / 'bnd2.img'
    digest = '54aedecad97540e6608acb1309e805de64d83771072eb08079a25406fd92b027'
    check(index.is_file() and image.is_file() and not index.is_symlink() and not image.is_symlink()
          and sha(index) == digest, 'Hot Pursuit stage mismatch')
    records = read_index(image)
    with image.open('rb') as f:
        def data(name):
            check(name in records, "Missing BND2 shader member")
            directory, offset, size = records[name]
            check(not directory and 0 < size <= 8 * 1024 * 1024, 'Invalid BND2 shader size')
            f.seek(offset)
            result = f.read(size)
            check(len(result) == size, 'Truncated BND2 shader')
            return result
        check(data('inputs.tsv') == f'010029B0118E8000 3fa577586319 {digest}\n'.encode(), 'Hot Pursuit stamp mismatch')
        stages = json.loads(index.read_bytes())
        for name in records:
            check(name == 'inputs.tsv' or (name[:16] in stages and re.fullmatch(
                r'[0-9a-f]{16}_b(?:[a-z]*|_np)\.(?:json|metallib)', name)), 'Unknown BND2 member')
        for key, stage in stages.items():
            meta = json.loads(data(key + '_b.json'))
            check(meta['key'] == key + '_b' and meta['chain'] == '3fa577586319'
                  and meta['stage'] == {'vertex': 'vs', 'pixel': 'ps'}[stage], 'Hot Pursuit reflection mismatch')
            for suffix in ('_b', '_b_np' if stage == 'vertex' else '_bx'):
                check(data(key + suffix + '.metallib').startswith(b'MTLB'), 'Invalid BND2 library')


def stage_nfs(archive, prefix, manifest, app, bundle):
    root = verify_nfs_base(archive, prefix, manifest, app)
    folder = root / 'msl'
    files = [folder / 'bnd2.img', folder / 'bnd2.json']
    extra = []
    if not any(f.exists() or f.is_symlink() for f in files):
        if not bundle:
            # A 686-stage baseline cannot load the extended prewarm list.
            return extra
        tool = Path(__file__).resolve().parents[1] / 'dm/ios/tools/export_nfs_stages.py'
        command(sys.executable, str(tool), str(bundle), str(root / 'dm/shader_map.tsv'), str(folder))
        extra.extend(files)
    verify_nfs_image(folder)
    if seed_classic_profile(root / 'dm', '010029B0118E8000'):
        extra.append(root / 'dm/pso_manifest.tsv')
    return extra


def pokken_stage_chain(resources):
    if (resources / 'msl/b-1deb92fd5515/drp.json').is_file():
        return '1deb92fd5515'
    return '3fa577586319'


def stage_pokken_stages(archive, prefix, manifest, app, nx):
    """Reuse a complete signed set, or export it once into the unsigned staging area."""
    resources = app / 'GameResources/0100b3f000be2000/Resources'
    target = resources / 'msl' / ('b-' + pokken_stage_chain(resources))
    extra = []
    if not target.exists():
        check(nx and Path(nx).is_dir(), 'Pokken 1.3.3 needs pokken_nx pointing to its extracted NX directory')
        tool = Path(__file__).resolve().parents[1] / 'dm/ios/tools/export_pokken_stages.py'
        command(sys.executable, str(tool), str(nx), str(resources))
        extra = sorted(target.iterdir())
    verify_pokken_stages(archive, prefix, manifest, app)
    # This renderer reads beside the signed shader map, not the Documents
    # overlay. Only seed after checking both the base and DRP stage sets.
    if seed_pokken_profile(resources / 'dm'):
        extra.append(resources / 'dm/pso_manifest.tsv')
    return extra


def seed_pokken_profile(folder):
    return seed_classic_profile(folder, '0100B3F000BE2000')


# Only replace shipped profiles for the exact same title. A locally learned
# profile, even one with the same header or record count, must survive.
NFS_SEED_632 = '515ad171b5b8c505f66e7204e66bf573a1cb3ef564c1466ed46a8f46f16f5a43'
NFS_SEED_631 = '9276027c68465b0c29949b2a0c772cb2b46e4bbe89cf786473cdeea5f17be7ff'
NFS_SEED_628 = 'e350d169c401d9f08973aa3ecef2eb243afb94a5f85db7778cd6a09fd958c8b0'
NFS_SEED_627 = '0b36f69aab7a6e63247786234460936ddc1d2a4dcd95c240ef5ec4f3d0a8ad05'
NFS_SEED_626 = '985343e5a21f01d1bc367876ce40a5899a0a1280a870464427b8c1d50a17a3c3'
NFS_SEED_625 = '6ab9372579ba85c23efeeb9e739fac23b24f9e71d02dab128c66f5766ec63e5c'


def seed_classic_profile(folder, title):
    path = folder / 'pso_manifest.tsv'
    compressed = folder / 'pso_manifest.tsv.gz'
    if (path.is_symlink() or not path.is_file() or compressed.exists()
            or compressed.is_symlink()):
        return False
    digest = sha(path)
    if digest != EMPTY_PROFILE and not (title == '010029B0118E8000' and digest in (NFS_SEED_625, NFS_SEED_626, NFS_SEED_627, NFS_SEED_628, NFS_SEED_631, NFS_SEED_632)):
        return False
    seed = Path(__file__).resolve().parents[1] / 'dm/ios/prewarm' / (title + '.tsv.gz')
    path.write_bytes(gzip.decompress(seed.read_bytes()))
    return True


def verify_pokken_stages(archive, prefix, manifest, app):
    """The auxiliary DRP set fills only missing keys in the signed 1.3.3 cartridge."""
    title = '0100B3F000BE2000'
    check(manifest.get('title_id') == title and manifest.get('min_os') == '16.1'
          and manifest.get('package_version') == 'v458752' and manifest.get('chain') == 'b-a3a5cfdab59c'
          and manifest.get('framework') == f'DmGame{title}.framework'
          and manifest.get('modules') == ['main', 'subsdk0', 'subsdk1', 'sdk'], 'Unexpected Pokken build')
    resources = f'GameResources/{title.lower()}/Resources/'
    table = archive.read(prefix + resources + 'dm/shader_map.tsv')
    check(hashlib.sha256(table).hexdigest() == '6b4247cc5e985fcc131a64970b4e9667668bd2b0fbc466624f69f43be6767d7c'
          and (app / resources / 'dm/shader_map.tsv').read_bytes() == table, 'Pokken base map mismatch')
    stamp = archive.read(prefix + resources + 'msl/b-a3a5cfdab59c/inputs.tsv').decode().splitlines()
    check(f'game\t{title}' in stamp and 'inputs\t630f2eae8c73' in stamp, 'Pokken base inputs mismatch')
    chain = pokken_stage_chain(app / resources)
    extra = app / resources / 'msl' / ('b-' + chain)
    stages = json.loads((extra / 'drp.json').read_bytes())
    digest = hashlib.sha256(json.dumps(stages, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    check(digest == 'fb6b3ee1f690eb9ddae2627636d68d92fffa348351383fd0f9234f356dbb6785', 'Pokken DRP key mismatch')
    for key, stage in stages.items():
        name = key + '_b'
        reflection = json.loads((extra / (name + '.json')).read_bytes())
        check(key.encode() not in table and reflection.get('key') == name and reflection.get('chain') == chain
              and reflection.get('stage') == {'vertex': 'vs', 'pixel': 'ps'}[stage]
              and (extra / (name + '.metallib')).read_bytes().startswith(b'MTLB'),
              'Invalid Pokken DRP stage ' + key)
        if stage == 'vertex':
            check((extra / (name + '_np.metallib')).read_bytes().startswith(b'MTLB'),
                  'Invalid Pokken non-point vertex stage ' + key)
        if reflection.get('entry_u_side'):
            check((extra / (name + 'x.metallib')).read_bytes().startswith(b'MTLB'),
                  'Invalid Pokken integer output stage ' + key)


def verify_link_resources(bridge, target, manifest, framework):
    """Require the original 1.0.2 shader set and all eight module tables on device."""
    check(manifest.get('title_id') == '010051400B17A000' and manifest.get('min_os') == '16.1'
          and manifest.get('package_version') == 'v131072' and manifest.get('chain') == 'b-a3a5cfdab59c'
          and manifest.get('framework') == 'DmGame010051400B17A000.framework'
          and manifest.get('modules') == ['main', 'sdk'], 'Unexpected EXTELLA LINK build')
    stamp = target + '/msl/b-a3a5cfdab59c/inputs.tsv'
    rows = bridge.run('cat ' + Q(stamp)).splitlines()
    check('game\t010051400B17A000' in rows and 'inputs\t00d2f1dbe3c7' in rows, 'LINK shader input mismatch')
    tables = {'shader_map.tsv': LINK_MAP}
    for module in manifest['modules']:
        for suffix in ('fixups', 'gates', 'obs', 'cuts'):
            name = f'{module}.{suffix}.tsv'
            tables[name] = sha(framework / 'dm' / name)
    for name, digest in tables.items():
        path = target + '/dm/' + name
        check(link_file_digest(bridge, path) == digest, 'LINK table mismatch: ' + name)


def link_file_digest(bridge, path):
    # The device file service can read app resources that are unavailable
    # to the bridge's shell. Hash the bytes via that service on the host.
    url = bridge.base + '/download_file?' + urllib.parse.urlencode({'path': path})
    with urllib.request.urlopen(url, timeout=25) as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def link_prewarm():
    seed = Path(__file__).resolve().parents[1] / 'dm/ios/prewarm/010051400B17A000.tsv.gz'
    return gzip.decompress(seed.read_bytes())


def seed_retained_link(bridge, target):
    """Upgrade only the original empty manifest or the exact previous LINK seed."""
    empty = 'dc4ae5f7e578050a9897c2df6b20b1acce94406f674dbac9b4862cbed29fcf88'
    previous = '138d0f4d07d46c3d3c017e2dba2c309af29866af7a831c80325d8f18cceb2c1c'
    directory = target + '/dm'
    path = directory + '/pso_manifest.tsv'
    safe = (f'test ! -L {Q(target)} && test ! -L {Q(directory)} && test ! -L {Q(path)} && '
            f'test -f {Q(path)} && test ! -e {Q(path + ".gz")} && test ! -L {Q(path + ".gz")}')
    stat = f'stat -c "%d:%i:%s:%Y:%u:%g:%a" {Q(path)}'
    identity = bridge.run(f'if {safe}; then {stat}; fi')
    if not re.fullmatch(r'(?:[0-9]+:){6}[0-7]{3}', identity):
        return False
    if int(identity.split(':')[2]) > 1024 * 1024:
        return False
    before = link_file_digest(bridge, path)
    # Exact 304-pipeline LINK seed, before the 1.0.2 sector-clear capture.
    tutorial = '6254eb64f1fa6a2214c9ee1bd81359d100e22b061b5736f44c1a66e16a032399'
    if before not in (empty, previous, tutorial):
        return False
    data = link_prewarm()
    digest = hashlib.sha256(data).hexdigest()
    if before == digest:
        return False
    piece = bridge.send(data)
    check(link_file_digest(bridge, piece) == digest, 'LINK seed transfer mismatch')
    check(link_file_digest(bridge, path) == before, 'LINK seed changed during staging')
    uid, gid, mode = identity.split(':')[-3:]
    bridge.run(f'''set -eu
        {safe} || exit 1
        test "$({stat})" = {Q(identity)}
        test -f {Q(piece)} && test ! -L {Q(piece)} || exit 1
        chown {uid}:{gid} {Q(piece)}
        chmod {mode} {Q(piece)}
        mv -- {Q(piece)} {Q(path)}''')
    check(link_file_digest(bridge, path) == digest, 'LINK installed seed mismatch')
    return True


# Render keys only. Both the retained code and shader inputs must match.
# Do not merge a test capture into the player's pso_user.tsv.
M2_PREWARM = {
    '0100E67012924000': ('v262144', 'b-a3a5cfdab59c', 'eddb645ae72c', ['main', 'sdk'],
                         'f1874d80565cf3568bb97361c62058b8bfe4f82efd67bed4a3d8b641a54140a0'),
    '01001F5010DFA000': ('v262144', 'b-ea90ed511690', 'e654725b39b5', ['main', 'subsdk1', 'sdk'],
                         'babb2c5c7cf0610915ef88c9aea767425368c2428c284dcba313942852afbd56'),
    '01008F6008C5E000': ('v1', 'b-a3a5cfdab59c', '8f96464ead24', ['main', 'sdk'],
                         '0acef3d615c73cee128700b649d511867d5a98d4e6e586fc93c0c687bdd729cc'),
}
EMPTY_PROFILE = '32ac70bcbc4f535c3a2781f44697459832551ab51d948309e0b54e5a3fc94e4f'


def matches_m2_profile(manifest, stamp):
    title = manifest.get('title_id')
    if title not in M2_PREWARM:
        return False
    version, chain, inputs, modules, _ = M2_PREWARM[title]
    return (manifest.get('min_os') == '16.1' and manifest.get('package_version') == version
            and manifest.get('chain') == chain and manifest.get('modules') == modules
            and manifest.get('framework') == f'DmGame{title}.framework'
            and f'game\t{title}' in stamp and f'inputs\t{inputs}' in stamp)


def seed_m2_profile(folder, manifest, stamp):
    if not matches_m2_profile(manifest, stamp):
        return False
    title = manifest['title_id']
    path = folder / 'pso_manifest.tsv'
    compressed = folder / 'pso_manifest.tsv.gz'
    if (path.is_symlink() or compressed.exists() or compressed.is_symlink()
            or (path.exists() and sha(path) != EMPTY_PROFILE)
            or sha(folder / 'shader_map.tsv') != M2_PREWARM[title][-1]):
        return False
    seed = Path(__file__).resolve().parents[1] / 'dm/ios/prewarm' / (title + '.tsv.gz')
    path.write_bytes(gzip.decompress(seed.read_bytes()))
    return True


def verify_m2_resources(bridge, target, manifest, framework):
    title = manifest['title_id']
    chain = M2_PREWARM[title][1]
    stamp = bridge.run('cat ' + Q(target + '/msl/' + chain + '/inputs.tsv')).splitlines()
    check(matches_m2_profile(manifest, stamp), 'M2 shader input mismatch')
    tables = {'shader_map.tsv': M2_PREWARM[title][-1]}
    for module in manifest['modules']:
        for suffix in ('fixups', 'gates', 'obs', 'cuts'):
            name = f'{module}.{suffix}.tsv'
            tables[name] = sha(framework / 'dm' / name)
    for name, digest in tables.items():
        check(link_file_digest(bridge, target + '/dm/' + name) == digest, 'M2 table mismatch: ' + name)


def seed_extella_link(folder, manifest, stamp):
    """The 16.1 renderer reads plain, classic PSO keys beside the shader map."""
    title = '010051400B17A000'
    if (manifest.get('title_id') != title or manifest.get('package_version') != 'v131072'
            or manifest.get('chain') != 'b-a3a5cfdab59c' or manifest.get('min_os') != '16.1'
            or f'game\t{title}' not in stamp or 'inputs\t00d2f1dbe3c7' not in stamp):
        return False
    path = folder / 'pso_manifest.tsv'
    if path.with_suffix('.tsv.gz').exists() or path.is_symlink():
        return False
    if path.exists() and any(row.strip() and not row.lstrip().startswith(b'#')
                             for row in path.read_bytes().splitlines()):
        return False
    # Never mix captures from different game revisions or shader libraries.
    if sha(folder / 'shader_map.tsv') != LINK_MAP:
        return False
    path.write_bytes(link_prewarm())
    return True


def prepare_shader_resources(ipa, framework, work, romfs_sha=None):
    """Export only new shader/module companions, with a binding to the exact source RomFS."""
    manifest = json.loads((framework / 'game.manifest.json').read_text())
    chain, title = manifest['chain'], manifest['title_id']
    check(re.fullmatch(r'b-[0-9a-f]{12}', chain) and re.fullmatch(r'[0-9A-F]{16}', title),
          'Invalid shader chain or title')
    layer = work / 'compatible-runtime'
    layer.mkdir(exist_ok=True)
    wanted = ('dm/', 'msl/' + chain + '/', 'msl/' + chain + '.img')
    with zipfile.ZipFile(ipa) as arc:
        prefix, info = inspect_app(arc)
        check(info['CFBundleIdentifier'].lower().endswith('.' + title.lower()), 'Build did not produce selected title')
        check(info['CFBundleShortVersionString'] == manifest['display_version'], 'Build and framework versions differ')
        if romfs_sha is None:
            name = prefix + 'romfs.img'
            if name in arc.namelist():
                with arc.open(name) as stream:
                    digest = hashlib.sha256()
                    for block in iter(lambda: stream.read(1024 * 1024), b''):
                        digest.update(block)
                    romfs_sha = digest.hexdigest()
            else:
                raise ValueError('This build needs an exact file-packed RomFS; provide its SHA-256 for a separate export')
        files = [n for n in arc.namelist() if not n.endswith('/') and n.startswith(prefix)
                 and n.removeprefix(prefix).startswith(wanted)]
        # A resource layer is private to this build; do not merge a stale layer.
        if (layer / 'dm').exists():
            shutil.rmtree(layer / 'dm')
        if (layer / 'msl').exists():
            shutil.rmtree(layer / 'msl')
        for name in files:
            path = layer / name.removeprefix(prefix)
            path.parent.mkdir(parents=True, exist_ok=True)
            with arc.open(name) as inp, path.open('wb') as out:
                shutil.copyfileobj(inp, out)
    stamp = (layer / 'msl' / chain / 'inputs.tsv').read_text().splitlines()
    check(f'game\t{title}' in stamp, 'Shader resource stamp does not match the title')
    for table in (framework / 'dm').iterdir():
        check((layer / 'dm' / table.name).read_bytes() == table.read_bytes(),
              f'Rewrite tables differ between framework and shader package: {table.name}')
    seed_extella_link(layer / 'dm', manifest, stamp)
    seed_m2_profile(layer / 'dm', manifest, stamp)
    (layer / 'source.sha256').write_text(romfs_sha + '\n')
    # The classic NVN runtime supports the compact mapped image. The device only
    # needs the readiness stamp, side data, and the image, not 50,000 loose files.
    folder = layer / 'msl' / chain
    packed = folder.with_suffix('.img')
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'dm/tools'))
    from pack_nvn_shader_image import pack, SHADER
    if not packed.exists():
        pack(folder, packed)
    archive = work / 'shader-layer.zip'
    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=3) as out:
        for path in sorted(layer.rglob('*')):
            if path.is_file() and not (path.parent == folder and SHADER.fullmatch(path.name)):
                out.write(path, path.relative_to(layer).as_posix())
    return archive


def install(signed, runtime, conf, work):
    bridge = Bridge(conf['bridge'])
    delta, changed, remove, prefix, original, manifest = signed
    title = manifest['title_id'].lower()
    bundle = conf['bundle_id']
    initial = verify_device(bridge, conf)
    check(initial['version'] == original['CFBundleVersion'], 'The installed app has changed since the chosen baseline')
    check(version(initial['minimum_os_version']) <= version(manifest['min_os']), 'Device app minimum no longer matches')
    live_plist = initial['bundle_path'] + '/Info.plist'
    with zipfile.ZipFile(conf['baseline_ipa']) as baseline:
        initial_plist = hashlib.sha256(baseline.read(prefix + 'Info.plist')).hexdigest()
    check(bridge.run('sha256sum < ' + Q(live_plist)).split()[0] == initial_plist, 'The installed app does not match the baseline IPA')
    games = initial['data_container'] + '/Documents/Games'
    games_identity = bridge.run(f'test ! -L {Q(games)} && stat -c "%d %i" {Q(games)}')
    slot = games + '/' + title
    target = slot + '/Resources'
    romfs = target + '/romfs.img'
    before_body = bridge.run(f'test ! -L {Q(romfs)} && stat -c "%s %d %i %Y" {Q(romfs)}')
    chain = manifest['chain']
    check(re.fullmatch(r'b-[0-9a-f]{12}', chain), 'Invalid shader chain')
    tables = {}
    pending = None
    nonce = secrets.token_hex(8)
    rollback_name = '/.tonton-previous-dm-' + nonce
    if runtime is not None:
        with zipfile.ZipFile(runtime) as arc:
            source_digest = arc.read('source.sha256').decode().strip()
            for name in arc.namelist():
                if name.startswith('dm/'):
                    relative = name.removeprefix('dm/')
                    check(re.fullmatch(r'[a-zA-Z0-9_-]+(?:[./][a-zA-Z0-9_-]+)*', relative),
                          'Unexpected compatibility runtime table path')
                    tables[relative] = hashlib.sha256(arc.read(name)).hexdigest()
            check(all(f'{module}.{suffix}.tsv' in tables for module in manifest['modules']
                      for suffix in ('fixups', 'gates', 'obs', 'cuts')), 'The runtime layer is missing signed module tables')
        expected = conf.get('verified_equivalent_romfs', {}).get(source_digest, source_digest)
        check(re.fullmatch(r'[0-9a-f]{64}', expected), 'Invalid expected local RomFS SHA-256')
        say('Checking the existing game image without transferring it')
        body = bridge.job('sha256sum < ' + Q(romfs), bridge.send(b'\n')).split()[0]
        check(body == expected, 'Existing RomFS is missing or differs from this build')
    elif title == '010029b0118e8000':
        with zipfile.ZipFile(conf['baseline_ipa']) as archive:
            root = verify_nfs_base(archive, prefix, manifest, work / 'signed-app' / prefix)
            if (root / 'msl/bnd2.img').exists():
                verify_nfs_image(root / 'msl')
    elif title == '0100b3f000be2000':
        with zipfile.ZipFile(conf['baseline_ipa']) as archive:
            verify_pokken_stages(archive, prefix, manifest, work / 'signed-app' / prefix)
    elif manifest['title_id'] in M2_PREWARM:
        framework = work / 'signed-app' / prefix / 'Frameworks' / manifest['framework']
        verify_m2_resources(bridge, target, manifest, framework)
    elif title == '0100f43008c44000':
        framework = work / 'signed-app' / prefix / 'Frameworks' / manifest['framework']
        verify_za_resources(bridge, target, manifest, framework)
    elif title == '010051400b17a000':
        framework = work / 'signed-app' / prefix / 'Frameworks' / manifest['framework']
        verify_link_resources(bridge, target, manifest, framework)
    elif title == '010020100cf62000':
        framework = work / 'signed-app' / prefix / 'Frameworks' / manifest['framework']
        with zipfile.ZipFile(conf['baseline_ipa']) as archive:
            verify_storm_resources(archive, prefix, manifest, framework)
    elif manifest.get('graphics_api') == 'gl':
        with zipfile.ZipFile(conf['baseline_ipa']) as archive:
            verify_bundled_gl(archive, prefix, manifest)
    else:
        check(title == '0400c3f00006e000' and 'retained_kart' in conf,
              'Missing verified shader resources')
    say('Sending only the signed update' + (' and matching shader resources' if runtime else ''))
    candidate = reassemble(bridge, signed, conf, work)
    if runtime is not None:
        payload = bridge.upload(runtime, work)
        pending = slot + '/.tonton-runtime-' + nonce
        bridge.job(f'set -eu; mkdir {Q(pending)}; unzip -q {Q(payload)} -d {Q(pending)}; '
                   f'test -s {Q(pending + "/msl/" + chain + ".img")}', bridge.send(b'\n'))
    staged_app = verify_device(bridge, conf)
    check(all(staged_app[k] == initial[k] for k in ('version', 'data_container', 'bundle_path')),
          'Installed app changed while staging')
    try:
        bridge.call('kill_app', {'bundle_id': bundle})
    except RuntimeError:
        front = bridge.call('get_frontmost_app', {})
        check(front.get('bundleId') != bundle, 'Could not close the running library for an in-place update')
    saved = save_fingerprint(bridge, games)
    def check_tables(directory):
        checks = '\n'.join(
            f'test "$(sha256sum < {Q(directory + "/" + name)} | cut -d " " -f1)" = {digest}'
            for name, digest in tables.items())
        bridge.job('set -eu\n' + checks, bridge.send(b'\n'))

    if pending:
        old_msl, new_msl = target + '/msl/', pending + '/msl/'
        # Add the shader chain without replacing a previous chain.
        for component in (chain, chain + '.img'):
            bridge.run('test ! -e ' + Q(old_msl + component) + ' && test ! -L ' + Q(old_msl + component))
        check_tables(pending + '/dm')
        bridge.run(f'''set -eu
    test -d {Q(target + "/dm")} && test ! -L {Q(target + "/dm")} && test ! -L {Q(target + "/msl")}
    cp -Rn {Q(target + "/dm/.")} {Q(pending + "/dm")}
    mv {Q(new_msl + chain)} {Q(old_msl + chain)}
    mv {Q(new_msl + chain + ".img")} {Q(old_msl + chain + ".img")}
    ''')
    local_receipt = work / 'install-pending.json'
    local_receipt.write_text(json.dumps(dict(candidate=candidate, old_dm=target + rollback_name if pending else None, staged_dm=pending+'/dm' if pending else None,
                                             expected=conf['app_version'], original_app=original['CFBundleVersion']),
                                        indent=2) + '\n')
    say('Installing the signed update over the existing TonTon gamebox')
    package_size = int(bridge.run(f'stat -c %s {Q(candidate)}'))
    started = time.monotonic()
    try:
        bridge.call('install_app', {'path': candidate}, timeout=240)
    except (RuntimeError, OSError):
        # MobileInstallation may still be extracting or verifying the IPA.
        say('Waiting for the device to register the expected app version')
    # A10X took over nine minutes to register one 2.8 GiB in-place update,
    # even though the bridge returned early. Keep observing the same request.
    deadline = time.monotonic() + 300
    if package_size >= (1 << 30):
        deadline = max(deadline, started + 900)
    installed = None
    while time.monotonic() < deadline:
        try:
            installed = verify_device(bridge, conf)
        except (OSError, RuntimeError, ValueError):
            time.sleep(5)
            continue
        if installed['version'] == conf['app_version']:
            break
        time.sleep(5)
    if installed is None or installed.get('version') != conf['app_version']:
        raise ValueError(f'Install has not been observed. Verified installer and previous resource tables are recorded in {local_receipt}.')
    old_container, new_container = initial['data_container'], installed['data_container']
    if new_container != old_container:
        # MobileInstallation may rename the data container during an in-place
        # update. An unchanged directory inode proves this is the same library,
        # not a freshly allocated or copied replacement.
        new_games = new_container + '/Documents/Games'
        check(bridge.run(f'test ! -e {Q(old_container)} && test ! -L {Q(old_container)} && '
                         f'test ! -L {Q(new_games)} && stat -c "%d %i" {Q(new_games)}') == games_identity,
              'App update did not retain the existing game library')
        games = new_games
        target = target.replace(old_container + '/', new_container + '/', 1)
        romfs = romfs.replace(old_container + '/', new_container + '/', 1)
        if pending:
            pending = pending.replace(old_container + '/', new_container + '/', 1)
        check(save_fingerprint(bridge, games) == saved, 'Save data changed after the container rename')
        check(bridge.run(f'stat -c "%s %d %i %Y" {Q(romfs)}') == before_body,
              'The renamed library does not contain the original game data')
        if pending:
            check_tables(pending + '/dm')
    if pending:
        # Publish the matching tables only after the shell update is observed.
        # The old tables remain available if promotion of the staged directory fails.
        rolled = target + rollback_name
        live_dm = target + '/dm'
        staged_dm = pending + '/dm'
        bridge.run(f'''set -eu
    mv {Q(live_dm)} {Q(rolled)}
    mv {Q(staged_dm)} {Q(live_dm)} || {{ mv {Q(rolled)} {Q(live_dm)}; exit 1; }}
    ''')
        check_tables(live_dm)
    if new_container != old_container:
        repaired_envs = repair_relocated_shader_envs(bridge, old_container, new_container)
        if repaired_envs:
            say(f'Updated relocated resource paths for {len(repaired_envs)} existing game(s)')
    for name, digest in changed.items():
        if name.endswith(('/Info.plist', '/DmGame', '/game.manifest.json', '/gl_shaders.tsv', '/gl_shaders.metallib')):
            live_path = installed['bundle_path'] + '/' + name.removeprefix(prefix)
            observed = bridge.job('sha256sum < ' + Q(live_path), bridge.send(b'\n')).split()[0]
            check(observed == digest, 'Installed component did not match signed update: ' + name)
    if runtime is None and title == '010051400b17a000' and seed_retained_link(bridge, target):
        say('Installed the first-battle LINK pipeline list')
    check(save_fingerprint(bridge, games) == saved, 'Save data changed during installation')
    check(bridge.run(f'stat -c "%s %d %i %Y" {Q(romfs)}') == before_body, 'Existing game body changed')
    result = dict(title_id=title, app_version=installed['version'], minimum_ios=manifest['min_os'],
                  saves_unchanged=True, existing_game_body_unchanged=True, runtime_tested=False)
    (work / 'install-verified.json').write_text(json.dumps(result, indent=2) + '\n')
    return result


def load_built_framework(work):
    location = work / 'ipa' / 'independent-host'
    info = json.loads((location / 'source.json').read_text())
    title = info['id']
    check(re.fullmatch(r'[A-F0-9]{16}', title), 'Invalid generated framework title')
    return location / f'DmGame{title}.framework', info['romfs_sha256']


def build_hook(argv):
    from build_tonton_compatible_framework import build_framework
    engine, patched, w, title, minimum, name, display, package, romfs, *modules = argv
    image = Path(romfs)
    check(image.is_file(), 'An existing gamebox install needs an exact RomFS image')
    directory = Path(w) / 'independent-host'
    output = build_framework(Path(engine).resolve(), Path(patched), directory, title, modules,
                             minimum, name, display, package_version=package)
    check(output.is_dir(), 'No built framework')
    (directory / 'source.json').write_text(json.dumps(dict(id=title, romfs_sha256=sha(image))) + '\n')


if __name__ == '__main__':
    try:
        if sys.argv[1:2] == ['build-framework']:
            build_hook(sys.argv[2:])
        else:
            p = argparse.ArgumentParser(description=__doc__)
            p.add_argument('--framework', required=True, type=Path)
            p.add_argument('--ipa', required=True, type=Path)
            p.add_argument('--device', required=True, type=Path)
            p.add_argument('--work', required=True, type=Path)
            p.add_argument('--romfs', type=Path)
            a = p.parse_args()
            manifest = json.loads((a.framework / 'game.manifest.json').read_text())
            conf = load_config(a.device)
            minimum = manifest['min_os']
            preflight(conf, minimum)
            a.work.mkdir(parents=True, exist_ok=True)
            with (a.work / 'install.lock').open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                signed = stage_signed_update(a.framework, conf, a.work, minimum)
                runtime = prepare_shader_resources(a.ipa, a.framework, a.work, sha(a.romfs) if a.romfs else None)
                print(json.dumps(install(signed, runtime, conf, a.work), indent=2))
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.CalledProcessError, zipfile.BadZipFile) as error:
        if isinstance(error, subprocess.CalledProcessError) and error.stderr:
            print(error.stderr.decode(errors='replace')[-1600:], file=sys.stderr)
        print(f'[RED] {error}', file=sys.stderr)
        sys.exit(1)
