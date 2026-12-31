"""The published Nix cache's files and upload order, without Nix or GitHub."""
from pathlib import Path
import subprocess
import tempfile
import unittest
import urllib.error
from unittest.mock import patch

import nix_cache

HASH = 'a' * 32
PATH = f'/nix/store/{HASH}-archive-1'
OTHER = '/nix/store/' + 'b' * 32 + '-glibc-2'
DATA = '/nix/store/' + 'c' * 32 + '-archive-1-data'


class NixCacheTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(); self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.key = self.root / 'key'; self.key.write_text('ours-1:secret\n')
        self.calls = []

    def output(self, *argv):
        self.calls.append(argv)
        if '--sigs' in argv: return f'{PATH}\tultimate theirs-1:AAA= ours-1:BBB='
        if '--hash' in argv: return 'sha256:abc'
        if '--size' in argv: return '9'
        if '--references' in argv: return OTHER + '\n' + PATH
        if '--requisites' in argv: return '\n'.join([OTHER, DATA, PATH])
        return ''

    def compress(self, path, target):
        target.write_bytes(b'nar')
        return 'f' * 64, 3

    def patched(self, names=frozenset()):
        return (patch.object(nix_cache, 'output', self.output), patch.object(nix_cache, 'compress', self.compress),
                patch.object(nix_cache, 'published', lambda: names))

    def files(self, *paths):
        return [nix_cache.key_of(path) + end for path in paths for end in ('.nar.xz', '.narinfo')]

    def publish(self, names):
        output, compress, published = self.patched(names)
        with output, compress, published, patch('builtins.print'), \
             patch.object(nix_cache, 'upstream_has', lambda path: path == OTHER): nix_cache.publish([PATH], self.key)
        return [[Path(word).name for word in call[2:]] for call in self.calls if call[0] == 'gh']

    def test_a_narinfo_is_flat_and_carries_only_our_signature(self):
        output, compress, _ = self.patched()
        with output, compress: archive, info = nix_cache.export(PATH, self.key, self.root)
        fields = dict(line.split(': ', 1) for line in info.read_text().splitlines())
        self.assertEqual((archive.name, info.name), (HASH + '.nar.xz', HASH + '.narinfo'))
        self.assertEqual(fields, {
            'StorePath': PATH, 'URL': archive.name, 'Compression': 'xz', 'FileHash': 'sha256:' + 'f' * 64,
            'FileSize': '3', 'NarHash': 'sha256:abc', 'NarSize': '9',
            'References': 'b' * 32 + '-glibc-2 ' + HASH + '-archive-1', 'Sig': 'ours-1:BBB='})

    def test_an_unsigned_path_or_one_outside_the_store_is_refused(self):
        self.key.write_text('absent-1:secret')
        with patch.object(nix_cache, 'output', self.output), self.assertRaisesRegex(ValueError, 'did not sign'):
            nix_cache.signature(PATH, self.key)
        for path in ('/tmp/x', PATH + '/bin/door', '--help'):
            with self.subTest(path), self.assertRaises(ValueError): nix_cache.key_of(path)

    def test_the_first_publication_creates_the_release_and_promises_last(self):
        calls = self.publish(None)
        self.assertEqual(calls[0][:2], ['create', nix_cache.TAG])
        self.assertIn('--latest=false', calls[0])
        self.assertEqual([call[2] for call in calls[1:]], ['nix-cache-info', *self.files(DATA, PATH)])

    def test_a_published_package_is_left_alone_and_a_half_published_one_is_finished(self):
        self.assertEqual(self.publish({'nix-cache-info', *self.files(DATA, PATH)}), [])
        self.assertEqual([call[2] for call in self.publish({'nix-cache-info', *self.files(DATA), HASH + '.nar.xz'})],
                         self.files(PATH))

    def test_only_a_plain_404_means_cache_nixos_org_lacks_a_path(self):
        for code in (404, 503):
            error = urllib.error.HTTPError('', code, '', {}, None)
            with self.subTest(code), patch.object(nix_cache.urllib.request, 'urlopen', side_effect=error):
                if code == 404: self.assertFalse(nix_cache.upstream_has(OTHER))
                else: self.assertRaises(urllib.error.HTTPError, nix_cache.upstream_has, OTHER)

    def test_a_release_that_cannot_be_read_is_not_taken_as_absent(self):
        for said, expected in (('release not found', None), ('HTTP 502', ValueError)):
            answer = subprocess.CompletedProcess([], 1, '', said)
            with self.subTest(said), patch.object(subprocess, 'run', return_value=answer):
                if expected is None: self.assertIsNone(nix_cache.published())
                else: self.assertRaises(expected, nix_cache.published)


if __name__ == '__main__': unittest.main()
