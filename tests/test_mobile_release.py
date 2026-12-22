import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts/mpv'))
import mobile
import mobile_release as release
import prepare


class MobileReleaseTests(unittest.TestCase):
    def test_mobile_inputs_are_locked(self):
        lock = json.loads(mobile.LOCK.read_text())
        self.assertEqual((lock['androidAPI'], lock['iOSDeploymentTarget']), (24, '15.0'))
        self.assertEqual(set(lock['sources']), {'libxml2', 'openssl'})
        for entry in lock['sources'].values():
            self.assertTrue(entry['url'].startswith('https://'))
            self.assertRegex(entry['sha256'], r'^[0-9a-f]{64}$')
        for name, sha256 in lock['patches'].items():
            self.assertEqual(prepare.digest(mobile.PATCHES / name), sha256)

    def test_android_audit_rejects_wrong_abi_alignment_dependency_and_exports(self):
        good = 'Machine: AArch64\n  LOAD 0x0 0x0 0x0 0x10 0x10 R E 0x4000\n'
        good += '  0x0001 (NEEDED) Shared library: [libc.so]\n'
        good += ''.join(
            f' {index}: 0x123 45 FUNC GLOBAL DEFAULT 12 {name}\n'
            for index, name in enumerate(sorted(release.REQUIRED_EXPORTS | {'JNI_OnLoad'}))
        )
        with patch.object(prepare, 'run', return_value=good):
            release.audit_android(Path('libmpv.so'), 'arm64-v8a', 'llvm-readelf')
        for old, new, error in [
            ('AArch64', 'ARM', 'Wrong Android ELF machine'),
            ('0x4000', '0x1000', 'not 16 KiB aligned'),
            ('libc.so', 'libc++_shared.so', 'Unexpected Android ELF dynamic entries'),
            ('DEFAULT 12 JNI_OnLoad', 'DEFAULT UND JNI_OnLoad', 'Missing native exports'),
        ]:
            with self.subTest(error=error), patch.object(prepare, 'run', return_value=good.replace(old, new)):
                with self.assertRaisesRegex(ValueError, error):
                    release.audit_android(Path('libmpv.so'), 'arm64-v8a', 'llvm-readelf')

    def test_verify_requires_every_asset_and_same_revision(self):
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary)
            assets = {}
            version, commit = 'v0.42.0-5', 'test-source'
            for name in release.ASSETS:
                file = out / name
                file.write_bytes(name.encode())
                assets[name] = {'sha256': prepare.digest(file), 'size': file.stat().st_size}
            prepare.atomic_json(out / release.MANIFEST, {
                'schemaVersion': 1, 'bundleVersion': version, 'sourceCommit': commit,
                'compatibility': 'libmpv-r29', 'assets': assets,
            })
            release.verify(out, version, commit)
            with self.assertRaisesRegex(ValueError, 'manifest provenance mismatch'):
                release.verify(out, version, 'wrong-source')
            file = out / release.IOS_ASSET
            file.write_bytes(b'X' * file.stat().st_size)
            with self.assertRaisesRegex(ValueError, 'digest mismatch'):
                release.verify(out, version, commit)
            file.unlink()
            with self.assertRaisesRegex(ValueError, 'asset set'):
                release.verify(out, version, commit)
