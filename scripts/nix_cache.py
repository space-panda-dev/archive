#!/usr/bin/env python3
"""Publish store paths CI built as a signed Nix cache in a GitHub release (ADR 0146).

    nix_cache.py export --key-file FILE --out DIR PATH...
    nix_cache.py publish --key-file FILE PATH...

A release holds files without folders, so each path becomes two flat files: a
compressed archive, and the `.narinfo` that describes and signs it. Published
are the named paths and everything they need that cache.nixos.org lacks: a
reader that misses one of those builds the package itself.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import lzma
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

UPSTREAM = 'https://cache.nixos.org'
TAG = 'nix-cache'
STORE_PATH = re.compile(r'/nix/store/([0-9a-z]{32})-[^/\s]+')
# Asked after cache.nixos.org (40), and only for what a reader is missing.
INFO = 'StoreDir: /nix/store\nWantMassQuery: 0\nPriority: 60\n'
NIX = ['nix', '--extra-experimental-features', 'nix-command']
NOTES = ('Haskell packages that CI built and tested from main, for `nix` to reuse instead of building '
         'them again. Not a version of Archive. See ADR 0146.')


def output(*argv):
    return subprocess.run(argv, check=True, stdout=subprocess.PIPE, text=True).stdout.strip()


def key_of(path):
    match = STORE_PATH.fullmatch(path)
    if not match: raise ValueError('not a store path: ' + path)
    return match.group(1)


def upstream_has(path):
    """Whether cache.nixos.org serves path. No clear answer is an error, not a no."""
    try:
        with urllib.request.urlopen(f'{UPSTREAM}/{key_of(path)}.narinfo', timeout=30): return True
    except urllib.error.HTTPError as error:
        if error.code == 404: return False
        raise


def ours(paths):
    """What paths need, themselves included, that cache.nixos.org lacks; dependencies first."""
    needed = output('nix-store', '--query', '--requisites', *paths).split()
    with ThreadPoolExecutor(16) as pool: upstream = list(pool.map(upstream_has, needed))
    return [path for path, there in zip(needed, upstream) if not there]


def signature(path, key_file):
    """The given key's signature of path, added to the local store."""
    name = Path(key_file).read_text().partition(':')[0].strip()
    if not name: raise ValueError('the signing key has no name')
    output(*NIX, 'store', 'sign', '--key-file', str(key_file), path)
    for word in output(*NIX, 'path-info', '--sigs', path).split():
        if word.startswith(name + ':'): return word
    raise ValueError('Nix did not sign ' + path)


def compress(path, target):
    """Write path's archive to target; (SHA-256 of the file, its size)."""
    digest = hashlib.sha256()
    packer = lzma.LZMACompressor(preset=6)
    with subprocess.Popen(['nix-store', '--dump', path], stdout=subprocess.PIPE) as dump, target.open('wb') as file:
        for block in iter(lambda: dump.stdout.read(1 << 20), b''):
            packed = packer.compress(block)
            digest.update(packed); file.write(packed)
        packed = packer.flush()
        digest.update(packed); file.write(packed)
    if dump.returncode: raise ValueError('could not read ' + path)
    return digest.hexdigest(), target.stat().st_size


def export(path, key_file, out):
    """Write path's two files into out; (the archive, the narinfo)."""
    key = key_of(path)
    sig = signature(path, key_file)
    archive = out / (key + '.nar.xz')
    file_hash, file_size = compress(path, archive)
    names = lambda text: ' '.join(line.rpartition('/')[2] for line in text.split())
    info = out / (key + '.narinfo')
    info.write_text(''.join(f'{field}: {value}\n' for field, value in (
        ('StorePath', path),
        ('URL', archive.name),
        ('Compression', 'xz'),
        ('FileHash', 'sha256:' + file_hash),
        ('FileSize', file_size),
        ('NarHash', output('nix-store', '--query', '--hash', path)),
        ('NarSize', output('nix-store', '--query', '--size', path)),
        ('References', names(output('nix-store', '--query', '--references', path))),
        ('Sig', sig),
    )))
    return archive, info


def published():
    """The release's file names, or None before the release exists."""
    answer = subprocess.run(['gh', 'release', 'view', TAG, '--json', 'assets', '--jq', '.assets[].name'],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if answer.returncode == 0: return set(answer.stdout.split())
    if 'release not found' in answer.stderr: return None
    raise ValueError('could not read the release: ' + answer.stderr.strip())


def publish(paths, key_file):
    names = published()
    with tempfile.TemporaryDirectory() as directory:
        out = Path(directory)
        if names is None:
            output('gh', 'release', 'create', TAG, '--prerelease', '--latest=false', '--title', 'Nix cache', '--notes', NOTES)
            names = set()
        if 'nix-cache-info' not in names:
            (out / 'nix-cache-info').write_text(INFO)
            output('gh', 'release', 'upload', TAG, str(out / 'nix-cache-info'))
        for path in ours(paths):
            if key_of(path) + '.narinfo' in names:
                print('already published: ' + path)
                continue
            # The narinfo last: it promises that the archive is there.
            for file in export(path, key_file, out):
                output('gh', 'release', 'upload', TAG, str(file), '--clobber')
            print('published: ' + path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.partition('\n')[0])
    parser.add_argument('action', choices=['export', 'publish'])
    parser.add_argument('--key-file', type=Path, required=True)
    parser.add_argument('--out', type=Path)
    parser.add_argument('paths', nargs='+')
    args = parser.parse_args(argv)
    for path in args.paths: key_of(path)
    if args.action == 'publish':
        publish(args.paths, args.key_file)
        return 0
    if args.out is None: parser.error('export needs --out')
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / 'nix-cache-info').write_text(INFO)
    for path in ours(args.paths): export(path, args.key_file, args.out)
    return 0


if __name__ == '__main__': sys.exit(main())
