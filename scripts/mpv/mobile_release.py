#!/usr/bin/env python3
"""Audit native slices, then assemble the exact filenames consumed by mpv_audio_kit."""
import argparse
import gzip
import json
from pathlib import Path
import plistlib
import re
import shutil
import tarfile
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import mobile
import prepare as p

PCM_EXPORTS = {f'mak_pcm_{name}' for name in (
    'create', 'write', 'finish', 'abort', 'buffered', 'consumed', 'state', 'release', 'release_all',
)}
REQUIRED_EXPORTS = PCM_EXPORTS | {'mpv_create', 'mpv_initialize', 'mpv_terminate_destroy',
                                'mpv_get_property', 'mpv_client_api_version'}
ANDROID_MACHINES = {'arm64-v8a': 'AArch64', 'armeabi-v7a': 'ARM', 'x86_64': 'Advanced Micro Devices X86-64'}
ANDROID_SYSTEM_LIBS = {'libc.so', 'libm.so', 'libdl.so', 'liblog.so',
                       'libandroid.so', 'libOpenSLES.so', 'libz.so'}
IOS_ASSET = 'libmpv_ios.xcframework.zip'
SOURCE_ASSET = 'libmpv-mobile-sources.tar.gz'
MANIFEST = 'mobile-manifest.json'
ASSETS = {*(f'libmpv_android-{abi}.so' for abi in mobile.ANDROID), IOS_ASSET, SOURCE_ASSET}


def verify_exports(symbols, required):
    if missing := required - symbols:
        raise ValueError(f'Missing native exports: {sorted(missing)}')


def audit_android(lib, abi, readelf):
    info = p.run([readelf, '--file-header', '--program-headers', '--dynamic', '--dyn-syms',
                  '--wide', lib], capture=True)
    machine = re.search(r'^\s*Machine:\s*(.+)$', info, re.M)
    if not machine or machine[1] != ANDROID_MACHINES[abi]:
        raise ValueError(f'Wrong Android ELF machine: {lib}')
    alignments = re.findall(r'^\s*LOAD\s+.*?\s+(0x[0-9a-fA-F]+)\s*$', info, re.M)
    if not alignments or any(int(value, 16) < 16384 for value in alignments):
        raise ValueError(f'ELF LOAD segments are not 16 KiB aligned: {lib}')
    libs = set(re.findall(r'\(NEEDED\).*?\[([^\]]+)\]', info))
    if not libs or libs - ANDROID_SYSTEM_LIBS or re.search(r'\((RPATH|RUNPATH|TEXTREL)\)', info):
        raise ValueError(f'Unexpected Android ELF dynamic entries: {lib}: {sorted(libs)}')
    symbols = set(re.findall(r'^\s*\d+:\s+\w+\s+\d+\s+\w+\s+GLOBAL\s+DEFAULT\s+(?!UND\b)\d+\s+(\w+)', info, re.M))
    verify_exports(symbols, REQUIRED_EXPORTS | {'JNI_OnLoad'})


def audit_ios(lib, target, deployment):
    sdk, arch, _ = mobile.IOS[target]
    if p.run(['lipo', '-archs', lib], capture=True).strip() != arch:
        raise ValueError(f'Wrong iOS slice architecture: {target}')
    info = p.run(['xcrun', 'vtool', '-show-build', lib], capture=True)
    expected_platform = 'IOS' if sdk == 'iphoneos' else 'IOSSIMULATOR'
    if set(re.findall(r'^\s*platform\s+(\w+)$', info, re.M)) != {expected_platform}:
        raise ValueError(f'Wrong Apple platform: {target}')
    if set(re.findall(r'^\s*minos\s+([0-9.]+)$', info, re.M)) != {deployment}:
        raise ValueError(f'Wrong iOS minimum version: {target}')
    deps = re.findall(r'^\s+(\S+) \(', p.run(['otool', '-L', lib], capture=True), re.M)
    install_name = '@rpath/libmpv.framework/libmpv'
    if not deps or deps[0] != install_name or any(
        not dep.startswith(('/usr/lib/', '/System/Library/Frameworks/')) for dep in deps[1:]
    ):
        raise ValueError(f'Unexpected iOS install name or dependencies: {target}: {deps}')
    symbols = p.run(['nm', '-gUj', lib], capture=True).splitlines()
    verify_exports({symbol.removeprefix('_') for symbol in symbols}, REQUIRED_EXPORTS)


def framework(directory, binaries, simulator, minimum):
    out = directory / 'libmpv.framework'
    out.mkdir(parents=True)
    lib = out / 'libmpv'
    p.run(['lipo', '-create', *binaries, '-output', lib])
    family = 'iPhoneSimulator' if simulator else 'iPhoneOS'
    (out / 'Info.plist').write_bytes(plistlib.dumps({
        'CFBundleExecutable': 'libmpv',
        'CFBundleIdentifier': 'io.hemusic.libmpv',
        'CFBundleInfoDictionaryVersion': '6.0',
        'CFBundleName': 'libmpv',
        'CFBundlePackageType': 'FMWK',
        'CFBundleShortVersionString': '0.42.0',
        'CFBundleVersion': '1',
        'CFBundleSupportedPlatforms': [family],
        'MinimumOSVersion': minimum,
    }))
    p.run(['codesign', '--force', '--sign', '-', out])
    p.run(['codesign', '--verify', '--strict', out])
    return out


def xcframework(binaries, minimum, work, destination):
    device = framework(work / 'device', [binaries['ios/arm64']], False, minimum)
    simulator = framework(work / 'simulator',
                          [binaries['ios-simulator/arm64'], binaries['ios-simulator/x86_64']], True, minimum)
    out = work / 'libmpv.xcframework'
    p.run(['xcodebuild', '-create-xcframework', '-framework', device, '-framework', simulator, '-output', out])
    with ZipFile(destination, 'w', compression=ZIP_DEFLATED, compresslevel=9) as zip_file:
        for file in sorted(out.rglob('*')):
            if file.is_file():
                entry = ZipInfo.from_file(file, file.relative_to(work))
                entry.date_time = (1980, 1, 1, 0, 0, 0)
                zip_file.writestr(entry, file.read_bytes(), compress_type=ZIP_DEFLATED)


def source_archive(work, cache, offline, lock, destination, records, ndk_notice):
    shared = json.loads(p.LOCK.read_text())['sources']
    entries = {**{name: shared[name] for name in mobile.SHARED_SOURCES}, **lock['sources']}
    root = work / 'libmpv-mobile-sources'
    sources = root / 'sources'
    sources.mkdir(parents=True)
    for name, entry in entries.items():
        archive = p.fetch(entry, cache, offline)
        shutil.copy2(archive, sources / archive.name)
        extracted = p.extract(archive, work / f'license-{name}', entry['root'])
        license_dir = root / 'licenses' / name
        license_dir.mkdir(parents=True)
        for notice in entry['licenses']:
            shutil.copy2(extracted / notice, license_dir / Path(notice).name)
    shutil.copy2(ndk_notice, root / 'licenses/android-ndk-NOTICE.toolchain')
    patches = root / 'patches'
    patches.mkdir()
    shutil.copy2(p.ROOT / 'patches' / mobile.common.AC4_PATCH, patches / mobile.common.AC4_PATCH)
    shutil.copytree(mobile.common.R29_DIR, patches / 'r29')
    shutil.copytree(mobile.PATCHES, patches / 'mobile')
    for file in ('LICENSE', 'LICENSES.md', 'requirements-build.txt'):
        shutil.copy2(p.ROOT / file, root / file)
    scripts = root / 'scripts/mpv'
    scripts.mkdir(parents=True)
    for file in ('prepare.py', 'build.py', 'audit_linux.py', 'mobile.py', 'sources.lock.json', 'mobile.lock.json'):
        shutil.copy2(Path(__file__).with_name(file), scripts / file)
    p.atomic_json(root / 'build-info.json', records)
    with destination.open('wb') as raw, gzip.GzipFile(filename='', fileobj=raw, mode='wb', mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode='w') as archive:
            for path in sorted(root.rglob('*')):
                if path.is_file():
                    info = tarfile.TarInfo(path.relative_to(work).as_posix())
                    info.size = path.stat().st_size
                    with path.open('rb') as contents:
                        archive.addfile(info, contents)


def input_slice(slices, target, name, commit):
    directory = slices / f"mobile-slice-{target.replace('/', '-')}"
    record = json.loads((directory / 'build-info.json').read_text())
    lib = directory / name
    if (record['target'], record['name'], record['sourceCommit'], record['compatibility'], record['sha256']) != (
        target, name, commit, 'libmpv-r29', p.digest(lib)
    ):
        raise ValueError(f'Slice provenance mismatch: {target}')
    return lib, record


def package(slices, out, cache, offline, readelf, version, commit):
    lock = json.loads(mobile.LOCK.read_text())
    out.mkdir(parents=True)
    binaries, records = {}, {}
    ndk_notice = None
    for target in mobile.TARGETS:
        system, arch = target.split('/')
        android = system == 'android'
        name = f'libmpv_android-{arch}.so' if android else 'libmpv'
        lib, records[target] = input_slice(slices, target, name, commit)
        if android:
            audit_android(lib, arch, readelf)
            notice = lib.with_name('NOTICE.toolchain')
            toolchain = records[target]['toolchain']
            notice_hash = p.digest(notice)
            if (toolchain['ndk'] != lock['androidNDK'] or toolchain['noticeSHA256'] != notice_hash
                    or (ndk_notice is not None and p.digest(ndk_notice) != notice_hash)):
                raise ValueError(f'Android NDK notice mismatch: {target}')
            ndk_notice = notice
            shutil.copy2(lib, out / name)
        else:
            audit_ios(lib, target, lock['iOSDeploymentTarget'])
            binaries[target] = lib
    with tempfile.TemporaryDirectory(prefix='mpv-mobile-') as directory:
        work = Path(directory)
        xcframework(binaries, lock['iOSDeploymentTarget'], work, out / IOS_ASSET)
        source_archive(work, cache, offline, lock, out / SOURCE_ASSET, records, ndk_notice)
    p.atomic_json(out / MANIFEST, {
        'schemaVersion': 1, 'bundleVersion': version, 'sourceCommit': commit,
        'compatibility': 'libmpv-r29', 'androidAPI': lock['androidAPI'],
        'iOSDeploymentTarget': lock['iOSDeploymentTarget'],
        'assets': {name: {'sha256': p.digest(out / name), 'size': (out / name).stat().st_size}
                   for name in sorted(ASSETS)},
    })
    verify(out, version, commit)


def verify(out, version, commit):
    manifest = json.loads((out / MANIFEST).read_text())
    if (manifest['schemaVersion'], manifest['bundleVersion'], manifest['sourceCommit'],
            manifest['compatibility']) != (1, version, commit, 'libmpv-r29'):
        raise ValueError('Mobile release manifest provenance mismatch')
    if set(manifest['assets']) != ASSETS or {path.name for path in out.iterdir()} != ASSETS | {MANIFEST}:
        raise ValueError('Wrong mobile release asset set')
    for name, record in manifest['assets'].items():
        asset = out / name
        if (asset.stat().st_size, p.digest(asset)) != (record['size'], record['sha256']):
            raise ValueError(f'Mobile release asset digest mismatch: {name}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', required=True)
    parser.add_argument('--source-commit', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--slices', type=Path, help='Package this directory instead of only verifying output')
    parser.add_argument('--readelf', default='llvm-readelf')
    parser.add_argument('--cache', type=Path, default=p.ROOT / 'build/mpv-cache')
    parser.add_argument('--offline', action='store_true')
    args = parser.parse_args()
    if args.slices:
        package(args.slices, args.output, args.cache, args.offline, args.readelf,
                args.version, args.source_commit)
    else:
        verify(args.output, args.version, args.source_commit)


if __name__ == '__main__':
    main()
