import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch as mock_patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts/mpv'))
import build
import install_windows_toolchain
import prepare
import smoke


class RecipeTests(unittest.TestCase):
    def test_recipe_digest_ignores_host_path_sort_order(self):
        def compare(left, right):
            return left.as_posix() < right.as_posix()

        def compare_case_insensitive(left, right):
            return left.as_posix().casefold() < right.as_posix().casefold()

        with mock_patch.object(Path, '__lt__', compare):
            expected = prepare.recipe_digest()
        with mock_patch.object(Path, '__lt__', compare_case_insensitive):
            self.assertEqual(prepare.recipe_digest(), expected)

    def test_archive_patch_applies_inside_repo(self):
        with tempfile.TemporaryDirectory() as work:
            checkout = Path(work)
            prepare.run(['git', 'init', '--quiet'], cwd=checkout)
            source = checkout / 'build' / 'source'
            source.mkdir(parents=True)
            original = source / 'sample.txt'
            original.write_bytes(b'old\n')
            patch = checkout / 'sample.patch'
            patch.write_bytes(b'diff --git a/sample.txt b/sample.txt\n'
                              b'--- a/sample.txt\n+++ b/sample.txt\n@@ -1 +1 @@\n-old\n+new\n')
            prepare.apply_archive_patch(source, patch)
            self.assertEqual(original.read_bytes(), b'new\n')

    def test_windows_toolchain_matches_runtime_source_lock(self):
        policy = json.loads(install_windows_toolchain.POLICY.read_text())
        for arch, msystem, triplet in [('amd64', 'CLANG64', 'x86_64'), ('arm64', 'CLANGARM64', 'aarch64')]:
            with self.subTest(arch=arch):
                shell, repository, packages = install_windows_toolchain.package_plan(f'windows/{arch}', policy)
                self.assertEqual((shell, repository), (msystem, msystem.lower()))
                prefix = f'mingw-w64-clang-{triplet}-'
                self.assertTrue(all(pkg.startswith(prefix) for pkg in packages))
                for pkg, version in policy['packageVersions'].items():
                    self.assertEqual(packages[prefix + pkg], version)
                for tool in ('clang', 'llvm', 'lld', 'libc++'):
                    self.assertEqual(packages[prefix + tool], packages[prefix + 'compiler-rt'])
                self.assertNotIn(prefix + 'libc++-runtime', packages)

    def test_pinned_versions_targets_and_https_digests(self):
        lock = json.loads((ROOT / 'scripts/mpv/sources.lock.json').read_text())
        ffmpeg = lock['sources']['ffmpeg']
        self.assertEqual((lock['mpvVersion'], lock['clientAPI'], ffmpeg['version']), ('0.42.0', '2.6', '9.1'))
        self.assertEqual(ffmpeg['url'], 'https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz')
        self.assertEqual(ffmpeg['sha256'], '1a4d394ae63d190a526cd052eb4415c156b5c5e2df37efab41a7de0b8fde2433')
        self.assertEqual(set(prepare.TARGETS), {'darwin/universal', 'windows/amd64', 'windows/arm64', 'linux/amd64', 'linux/arm64'})
        for entry in lock['sources'].values():
            self.assertTrue(entry['url'].startswith('https://'))
            self.assertRegex(entry['sha256'], r'^[0-9a-f]{64}$')

    def test_ffmpeg_options_by_platform(self):
        def requested(options, kind):
            prefix = f'--enable-{kind}='
            return set(next(option[len(prefix):] for option in options if option.startswith(prefix)).split(','))

        darwin_flags = {'--enable-small', '--enable-lto=thin', '--enable-securetransport', '--enable-libxml2'}
        for system in ('darwin', 'linux', 'windows'):
            with self.subTest(system=system):
                options = build.ffmpeg_options(Path('/tmp/prefix'), '', '', system)
                self.assertTrue({'--disable-gpl', '--disable-nonfree', '--enable-demuxers'} <= set(options))
                decoders = requested(options, 'decoder')
                self.assertTrue({'dst', 'ac4', 'atrac9', 'pcm*', 'adpcm*'} <= decoders)
                self.assertTrue({'equalizer', 'anequalizer', 'alimiter'} <= requested(options, 'filter'))
                protocols = requested(options, 'protocol')
                self.assertTrue({'file', 'http', 'tcp', 'udp', 'pipe', 'crypto', 'httpproxy'} <= protocols)
                self.assertEqual(protocols & {'https', 'tls'}, {'https', 'tls'} if system == 'darwin' else set())
                self.assertEqual(set(options) & darwin_flags, darwin_flags if system == 'darwin' else set())

    def test_mverb_is_opt_in_and_registers_filter(self):
        default = build.ffmpeg_options(Path('/tmp/prefix'), '', '', 'darwin')
        local = build.ffmpeg_options(Path('/tmp/prefix'), '', '', 'darwin', mverb=True)
        self.assertFalse(any('hemverb' in option for option in default))
        self.assertIn('--disable-gpl', default)
        self.assertIn('--enable-gpl', local)
        self.assertIn('--enable-version3', local)
        self.assertIn('--extra-version=he-qq-limiter-v1-he-qq-ambience-v1', default)
        self.assertIn('--extra-version=he-qq-limiter-v1-he-qq-ambience-v1-he-mverb-v1', local)
        filters = next(option for option in local if option.startswith('--enable-filter='))
        self.assertIn('hemverb', filters.split('=', 1)[1].split(','))
        with tempfile.TemporaryDirectory() as directory:
            ffmpeg = Path(directory)
            avfilter = ffmpeg / 'libavfilter'
            avfilter.mkdir()
            (avfilter / 'allfilters.c').write_text('extern const FFFilter ff_af_haas;\n')
            (avfilter / 'Makefile').write_text('OBJS-$(CONFIG_HAAS_FILTER)                   += af_haas.o\n')
            build.install_mverb_filter(ffmpeg)
            self.assertIn('ff_af_hemverb;', (avfilter / 'allfilters.c').read_text())
            self.assertIn('af_hemverb.o hemverb_bridge.o', (avfilter / 'Makefile').read_text())
            self.assertTrue((avfilter / 'hemverb_bridge.h').is_file())
            build.install_ambience_filter(ffmpeg)
            self.assertIn('ff_af_heqqambience;', (avfilter / 'allfilters.c').read_text())
            self.assertIn('af_heqqambience.o', (avfilter / 'Makefile').read_text())
            self.assertEqual(
                (avfilter / 'af_heqqambience.c').read_bytes(),
                (build.AMBIENCE_DIR / 'af_heqqambience.c').read_bytes())

    def test_room80_uses_separate_macos_gplv3_recipe(self):
        cache = Path('/tmp/cache')
        with mock_patch.dict('os.environ', {'HE_MPV_MVERB': '1', 'HE_MPV_ROOM80': '0'}):
            old = prepare.recipe_digest()
            self.assertEqual(prepare.prepared_dir(cache).name, 'prepared-mverb')
        with mock_patch.dict('os.environ', {'HE_MPV_MVERB': '1', 'HE_MPV_ROOM80': '1'}):
            self.assertTrue(prepare.room80_enabled('darwin/universal'))
            self.assertNotEqual(prepare.recipe_digest(), old)
            self.assertEqual(prepare.prepared_dir(cache).name, 'prepared-mverb-room80')
            with self.assertRaisesRegex(ValueError, 'macOS GPLv3'):
                prepare.room80_enabled('linux/amd64')
        with mock_patch.dict('os.environ', {'HE_MPV_MVERB': '0', 'HE_MPV_ROOM80': '1'}):
            with self.assertRaisesRegex(ValueError, 'macOS GPLv3'):
                prepare.room80_enabled('darwin/arm64')
        self.assertEqual(set(prepare.room80_sources()), {'resonance', 'eigen', 'pffft'})
        default = build.ffmpeg_options(cache, '', '', 'darwin')
        local = build.ffmpeg_options(cache, '', '', 'darwin', mverb=True, room80=True)
        self.assertFalse(any('heroom80' in option for option in default))
        self.assertIn('--enable-version3', local)
        self.assertIn('--extra-libs=-lheroom80 -lc++', local)
        self.assertTrue(any(option.startswith('--enable-filter=') and option.endswith(',heroom80') for option in local))
        self.assertIn('--extra-version=he-qq-limiter-v1-he-qq-ambience-v1-he-mverb-v1-he-qq-room80-v1', local)

    def test_validate_ffmpeg_config_rejects_disabled_dst_and_missing_platform_features(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            (source / 'config.h').write_text('#define CONFIG_GPL 0\n#define CONFIG_NONFREE 0\n')
            components = source / 'config_components.h'
            components.write_text('#define CONFIG_DST_DECODER 0\n')
            with self.assertRaisesRegex(ValueError, r'CONFIG_DST_DECODER=1 \(got 0\).*CONFIG_HLS_DEMUXER=1'):
                build.validate_ffmpeg_config(source, 'linux')
            with self.assertRaisesRegex(ValueError, 'CONFIG_HTTPS_PROTOCOL=1.*CONFIG_DASH_DEMUXER=1'):
                build.validate_ffmpeg_config(source, 'darwin')
            with self.assertRaisesRegex(ValueError, 'CONFIG_HTTPS_PROTOCOL=0.*CONFIG_DASH_DEMUXER=0'):
                build.validate_ffmpeg_config(source, 'windows')

    def test_darwin_exports_come_from_public_headers_and_only_apply_to_libmpv_link(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            headers = source / 'include/mpv'
            headers.mkdir(parents=True)
            (headers / 'client.h').write_text('MPV_EXPORT const char *mpv_client_name(void);\nvoid mpv_private(void);\n')
            stream = source / 'stream'
            stream.mkdir()
            (stream / 'mak_pcm.h').write_text('MPV_EXPORT void mak_pcm_release_all(void);\n'
                                              'void mak_pcm_private(void);\n')
            meson = source / 'meson.build'
            meson.write_text("libmpv = library('mpv', sources,\n"
                             "                 link_args: cc.get_supported_link_arguments(['-Wl,-Bsymbolic']),\n"
                             "                 build_by_default: true)\n")
            self.assertEqual(build.apply_darwin_mpv_exports(source), ['_mak_pcm_release_all', '_mpv_client_name'])
            self.assertEqual((source / 'libmpv-darwin.exports').read_text(), '_mak_pcm_release_all\n_mpv_client_name\n')
            self.assertIn("link_args: ['-Wl,-dead_strip', '-Xlinker', '-exported_symbols_list',", meson.read_text())

    def test_validate_darwin_mpv_compiler_options_checks_last_optimization_flag(self):
        with tempfile.TemporaryDirectory() as directory:
            build_dir = Path(directory)
            commands = build_dir / 'compile_commands.json'
            prefix = 'clang -flto=thin '
            for optimization in ('-O3 -Os', '-Os -O3'):
                commands.write_text(json.dumps([{'command': prefix + optimization, 'file': 'player.c'}]))
                if optimization.endswith('-Os'):
                    build.validate_darwin_mpv_compiler_options(build_dir)
                else:
                    with self.assertRaisesRegex(ValueError, 'lacks effective -Os'):
                        build.validate_darwin_mpv_compiler_options(build_dir)

    def test_dsf_fmt_layout_is_parseable(self):
        with tempfile.TemporaryDirectory() as directory:
            file = smoke.samples(Path(directory))[1]
            data = file.read_bytes()
            self.assertEqual(data[:4], b'DSD ')
            self.assertEqual(data[28:32], b'fmt ')
            size = int.from_bytes(data[32:40], 'little')
            self.assertEqual(size, 52)
            version, format_id, channel_type, channels, rate, bits, count, block, reserved = __import__('struct').unpack_from('<IIIIIIQII', data, 40)
            self.assertEqual((version, format_id, channel_type, channels, rate, bits, block, reserved), (1, 0, 2, 2, 2822400, 1, 4096, 0))
            self.assertGreater(count, 0)

    def test_lua_options_supported_and_dst_sample_is_explicit(self):
        text = (ROOT / 'scripts/mpv/build.py').read_text()
        self.assertIn("'-Dlua=lua52'", text)
        self.assertNotIn("'-Dlua=disabled'", text)
        smoke_text = (ROOT / 'scripts/mpv/smoke.py').read_text()
        self.assertIn('codec != expected_codec', smoke_text)
        self.assertIn('resolve(strict=True), "dst"', smoke_text)
        self.assertIn('resolve(strict=True), "ac4"', smoke_text)
        self.assertIn('not-executed: no --dst-sample supplied', smoke_text)

    def test_workflow_validation_and_platform_contracts(self):
        text = (ROOT / '.github/workflows/bundle.yml').read_text()
        for item in ('asset_name:', 'CLANG64', 'CLANGARM64', 'msys2 {0}', 'requirements-build.txt', 'GITHUB_SHA', 'ubuntu:22.04@sha256:'):
            self.assertIn(item, text)
        self.assertNotIn('name: libmpv-${{ matrix.target }}', text)
        self.assertEqual(text.count('prepare.py --fetch-only --target'), 3)
        self.assertEqual(text.count('python scripts/validate_dst.py --resources'), 3)
        self.assertEqual(text.count('--verify-equalizer'), 3)
        self.assertEqual(text.count('--verify-r29'), 3)
        self.assertIn('apt-get install -y ca-certificates build-essential binutils git ', text)
        self.assertIn('make diffutils git tar xz curl python', text)
        self.assertIn('--draft --title', text)

    def test_ac4_patch_digest(self):
        self.assertEqual(prepare.digest(ROOT / 'patches' / build.AC4_PATCH), build.AC4_PATCH_SHA256)

    def test_qq_limiter_patch_digest(self):
        path = ROOT / 'patches' / build.QQ_LIMITER_PATCH
        self.assertEqual(prepare.digest(path), build.QQ_LIMITER_PATCH_SHA256)

    def test_r29_patch_order_and_digests(self):
        baseline = json.loads((build.R29_DIR / 'upstream.json').read_text())
        order = [(entry['component'], entry['file']) for entry in baseline['patches']]
        self.assertEqual(order, [('ffmpeg', 'ffmpeg-9.1.patch'), ('mpv', 'mpv.patch'),
                                 ('mpv', 'pcm-tap-per-core.patch')])
        for entry in baseline['patches']:
            self.assertEqual(prepare.digest(build.R29_DIR / entry['file']), entry['sha256'])


if __name__ == '__main__':
    unittest.main()
