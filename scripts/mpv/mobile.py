#!/usr/bin/env python3
"""Build Android and iOS libmpv slices with the common desktop source patches."""
import argparse
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil

import build as common
import prepare as p

LOCK = Path(__file__).with_name('mobile.lock.json')
PATCHES = p.ROOT / 'patches/mobile'
ANDROID = {
    'arm64-v8a': ('aarch64-linux-android', 'aarch64', 'android-arm64'),
    'armeabi-v7a': ('armv7a-linux-androideabi', 'arm', 'android-arm'),
    'x86_64': ('x86_64-linux-android', 'x86_64', 'android-x86_64'),
}
IOS = {
    'ios/arm64': ('iphoneos', 'arm64', ''),
    'ios-simulator/arm64': ('iphonesimulator', 'arm64', '-simulator'),
    'ios-simulator/x86_64': ('iphonesimulator', 'x86_64', '-simulator'),
}
TARGETS = [*(f'android/{abi}' for abi in ANDROID), *IOS]
SHARED_SOURCES = ('ffmpeg', 'mpv', 'libplacebo', 'fast_float', 'vulkan-headers')


def android_tools(ndk, lock):
    if not ndk:
        raise ValueError('Pass --ndk or set ANDROID_NDK_HOME')
    revision = re.search(r'^Pkg.Revision\s*=\s*(\S+)', (ndk / 'source.properties').read_text(), re.M)
    if not revision or revision[1] != lock['androidNDK']:
        raise ValueError(f"Android NDK {lock['androidNDK']} required: {ndk}")
    host_dir = {'Darwin': 'darwin-x86_64', 'Linux': 'linux-x86_64'}[platform.system()]
    return (ndk / 'toolchains/llvm/prebuilt' / host_dir / 'bin').resolve(strict=True)


def cross_file(path, commands, system, family, cpu, flags, link, pkgconf):
    binaries = {**commands, 'pkg-config': [str(pkgconf)]}
    machine = f"system = '{system}'\ncpu_family = '{family}'\ncpu = '{cpu}'\nendian = 'little'\n"
    languages = [lang for lang in commands if lang in ('c', 'cpp', 'objc', 'objcpp')]
    builtins = {f'{lang}_args': flags for lang in languages}
    builtins.update({f'{lang}_link_args': link for lang in languages})
    path.write_text(
        '[binaries]\n' + ''.join(f'{key} = {value!r}\n' for key, value in binaries.items())
        + '\n[host_machine]\n' + machine + '\n[properties]\nneeds_exe_wrapper = true\n'
        + '\n[built-in options]\n' + ''.join(f'{key} = {value!r}\n' for key, value in builtins.items()),
        encoding='utf-8',
    )


def checked_patch(lock, name):
    patch = PATCHES / name
    if p.digest(patch) != lock['patches'][name]:
        raise ValueError(f'Mobile patch digest mismatch: {name}')
    return patch


def apply_patch(lock, name, source):
    patch = checked_patch(lock, name)
    p.run(['git', 'apply', '--check', patch], cwd=source)
    p.run(['git', 'apply', patch], cwd=source)


def android_notice(ndk, output, lock):
    notice = output / 'NOTICE.toolchain'
    shutil.copy2(ndk / notice.name, notice)
    return {'ndk': lock['androidNDK'], 'noticeSHA256': p.digest(notice)}


def android_deps(execute, source, prefix, tools, ndk, triplet, openssl_target, api, env, jobs):
    openssl_env = {**env, 'PATH': f'{tools}{os.pathsep}{env["PATH"]}', 'ANDROID_NDK_ROOT': str(ndk)}
    for key in ('CC', 'CXX', 'AR', 'RANLIB', 'STRIP', 'CFLAGS', 'CXXFLAGS', 'LDFLAGS'):
        openssl_env.pop(key, None)
    ssl = source['openssl']
    execute(['perl', 'Configure', openssl_target, f'-D__ANDROID_API__={api}', '-fPIC',
             f'--prefix={prefix}', '--libdir=lib', 'no-shared', 'no-tests', 'no-apps',
             'no-module', 'no-asm'], ssl, openssl_env)
    execute(['make', f'-j{jobs}'], ssl, openssl_env)
    execute(['make', 'install_sw'], ssl, openssl_env)
    xml = source['libxml2']
    execute([xml / 'configure', f'--prefix={prefix}', f'--host={triplet}',
             '--disable-shared', '--enable-static', '--without-python', '--without-iconv',
             '--without-icu', '--without-lzma', '--without-zlib'], xml)
    execute(['make', f'-j{jobs}'], xml)
    execute(['make', 'install'], xml)


def build_slice(target, stage, cache, offline, ndk, jobs):
    lock = json.loads(LOCK.read_text())
    shared = json.loads(p.LOCK.read_text())
    entries = {name: shared['sources'][name] for name in SHARED_SOURCES}
    is_android = target.startswith('android/')
    if is_android:
        entries.update(lock['sources'])
    archives = {name: p.fetch(entry, cache, offline) for name, entry in entries.items()}
    work, prefix = stage / 'work', stage / 'prefix'
    pkgdir = prefix / 'lib/pkgconfig'
    pkgdir.mkdir(parents=True)
    sources = {name: p.extract(file, work / name, entries[name]['root']) for name, file in archives.items()}
    baseline = common.apply_source_patches(sources)
    family_opts = []
    env = os.environ.copy()
    host_options = []
    if platform.system() == 'Darwin':
        # The host generators must be macOS binaries, even with an iOS SDK
        # selected in the caller's environment.
        env.pop('SDKROOT', None)
        host_sdk = p.run(['xcrun', '--sdk', 'macosx', '--show-sdk-path'], capture=True).strip()
        host_sdk_flags = shlex.join(['-isysroot', host_sdk])
        host_options += ['--host-cc=clang', f'--host-cflags={host_sdk_flags}',
                         f'--host-ldflags={host_sdk_flags}']
    libpath = f'-L{prefix / "lib"}'
    cflags = ['-O2', '-fPIC', f'-I{prefix / "include"}']
    ldflags = [libpath]
    if is_android:
        abi = target.split('/')[1]
        triplet, family, openssl_target = ANDROID[abi]
        tools = android_tools(ndk, lock)
        api = lock['androidAPI']
        cc, cxx = [str(tools / f'{triplet}{api}-clang')], [str(tools / f'{triplet}{api}-clang++')]
        ar, ranlib, strip = ([str(tools / tool)] for tool in ('llvm-ar', 'llvm-ranlib', 'llvm-strip'))
        system, cpu = 'android', family
        family_opts += ['-Daudiotrack=enabled', '-Daaudio=enabled', '-Dopensles=enabled']
        ldflags += ['-Wl,-z,max-page-size=16384']
        cflags += ['-D_FILE_OFFSET_BITS=64']
    else:
        sdk_name, arch, suffix = IOS[target]
        sdk = Path(p.run(['xcrun', '--sdk', sdk_name, '--show-sdk-path'], capture=True).strip())
        arch_target = f"{arch}-apple-ios{lock['iOSDeploymentTarget']}{suffix}"
        cc, cxx = ['clang'], ['clang++']
        ar, ranlib, strip = ['ar'], ['ranlib'], ['strip']
        cflags += ['-target', arch_target, '-isysroot', str(sdk)]
        ldflags += ['-target', arch_target, '-isysroot', str(sdk)]
        system, family, cpu = 'ios', 'aarch64' if arch == 'arm64' else 'x86_64', arch
        family_opts += ['-Daudiounit=enabled', '-Davfoundation=enabled', '-Dswift-build=disabled']
        env.update(HE_MPV_APPLE_SDK=sdk_name)

    pkg_config = shutil.which('pkgconf') or shutil.which('pkg-config')
    if not pkg_config:
        raise ValueError('pkgconf is required (install it on the build host)')
    pkg_wrapper = stage / 'static-pkg-config'
    pkg_wrapper.write_text(f'#!/bin/sh\nexec {shlex.quote(pkg_config)} --static "$@"\n', encoding='utf-8')
    pkg_wrapper.chmod(0o755)
    env.update(CC=shlex.join(cc), CXX=shlex.join(cxx), AR=shlex.join(ar),
               RANLIB=shlex.join(ranlib), STRIP=shlex.join(strip), PKG_CONFIG=str(pkg_wrapper),
               PKG_CONFIG_PATH='', PKG_CONFIG_LIBDIR=str(pkgdir), CFLAGS=shlex.join(cflags),
               CXXFLAGS=shlex.join(cflags), LDFLAGS=shlex.join(ldflags), SOURCE_DATE_EPOCH='1793836800')
    commands = []

    def execute(args, cwd=None, overridden_env=None):
        commands.append(p.command_args(args))
        return p.run(args, cwd, overridden_env if overridden_env is not None else env)

    apply_patch(lock, f'{system}.patch', sources['mpv'])
    ffmpeg = sources['ffmpeg']
    if is_android:
        apply_patch(lock, 'ffmpeg-android-tls.patch', ffmpeg)
        pem = checked_patch(lock, 'cacert.pem').read_bytes()
        rows = (', '.join(f'0x{byte:02x}' for byte in pem[i:i + 12]) for i in range(0, len(pem), 12))
        (ffmpeg / 'libavformat/ca_bundle_data.c').write_text(
            'const unsigned char ff_ca_bundle_pem[] = {\n    ' + ',\n    '.join(rows) +
            f'\n}};\nconst unsigned int ff_ca_bundle_pem_len = {len(pem)}u;\n', encoding='utf-8')
        android_deps(execute, sources, prefix, tools, ndk.resolve(), triplet, openssl_target, api, env, jobs)
    else:
        common.darwin_sdk_libxml2(sdk, pkgdir / 'libxml-2.0.pc')

    binaries = {'c': cc, 'cpp': cxx, 'ar': ar, 'strip': strip}
    if not is_android:
        binaries.update(objc=cc, objcpp=cxx)
    cross = stage / 'cross.ini'
    cross_file(cross, binaries, system, family, cpu, cflags, ldflags, pkg_wrapper)

    def meson(component, options):
        directory = work / f'{component}-build'
        execute(['meson', 'setup', directory, sources[component], '--cross-file', cross,
                 f'--prefix={prefix}', '--libdir=lib', '--buildtype=release',
                 '--wrap-mode=nodownload', '-Db_staticpic=true', '-Db_lundef=true',
                 '-Dauto_features=disabled', *options])
        execute(['meson', 'compile', '-C', directory, f'-j{jobs}'])
        execute(['meson', 'install', '-C', directory])

    shutil.copytree(sources['fast_float'] / 'include/fast_float',
                    sources['libplacebo'] / '3rdparty/fast_float/include/fast_float', dirs_exist_ok=True)
    shutil.copytree(sources['vulkan-headers'] / 'include', prefix / 'include', dirs_exist_ok=True)
    meson('libplacebo', ['--default-library=static', '-Ddemos=false', '-Dtests=false',
                         '-Dbench=false', '-Dfuzz=false'])
    execute([ffmpeg / 'configure',
             *common.ffmpeg_options(prefix, shlex.join(cflags), shlex.join(ldflags), system),
             '--enable-cross-compile', '--target-os=' + ('android' if is_android else 'darwin'),
             f'--arch={family}', f'--cc={env["CC"]}', f'--cxx={env["CXX"]}',
             f'--ar={env["AR"]}', f'--ranlib={env["RANLIB"]}', f'--strip={env["STRIP"]}',
             f'--pkg-config={pkg_wrapper}', '--disable-iconv', *host_options], ffmpeg)
    common.validate_ffmpeg_config(ffmpeg, system)
    execute(['make', f'-j{jobs}'], ffmpeg)
    execute(['make', 'install'], ffmpeg)

    mpv = sources['mpv']
    if is_android:
        version_script = stage / 'android.exports'
        version_script.write_text('{ global: mpv_*; mak_pcm_*; JNI_OnLoad; local: *; };\n', encoding='utf-8')
        ldflags += [f'-Wl,--version-script={version_script}', '-lc++_static', '-lc++abi']
    else:
        common.apply_darwin_mpv_exports(mpv)
        ldflags += ['-lc++']
    cross_file(cross, binaries, system, family, cpu, cflags, ldflags, pkg_wrapper)
    meson('mpv', ['--default-library=shared', '-Dcplayer=false', '-Dlibmpv=true', '-Dgpl=false',
                  '-Dbuild-date=false', '-Dlua=disabled', '-Dgl=disabled', '-Dvulkan=disabled',
                  *family_opts])

    output = stage / 'output'
    output.mkdir()
    name = f'libmpv_android-{abi}.so' if is_android else 'libmpv'
    lib = output / name
    if is_android:
        shutil.copy2((prefix / 'lib/libmpv.so').resolve(strict=True), lib)
        p.run([*strip, '--strip-unneeded', lib])
    else:
        shutil.copy2((prefix / 'lib/libmpv.dylib').resolve(strict=True), lib)
        p.run(['install_name_tool', '-id', '@rpath/libmpv.framework/libmpv', lib])
        p.run(['strip', '-x', lib])
    evidence = {
        'target': target, 'name': name, 'sha256': p.digest(lib),
        'sourceCommit': os.environ.get('GITHUB_SHA'),
        'compatibility': baseline['release'],
        'commands': commands, 'toolchain': {'cc': p.run([*cc, '--version'], capture=True)},
    }
    if is_android:
        evidence['toolchain'].update(android_notice(ndk, output, lock))
    p.atomic_json(output / 'build-info.json', evidence)
    return lib


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target', required=True, choices=TARGETS)
    parser.add_argument('--stage', required=True, type=Path)
    parser.add_argument('--cache', type=Path, default=p.ROOT / 'build/mpv-cache')
    parser.add_argument('--ndk', type=Path, default=os.environ.get('ANDROID_NDK_HOME'))
    parser.add_argument('--offline', action='store_true')
    parser.add_argument('--jobs', type=int, default=min(os.cpu_count() or 2, 8))
    args = parser.parse_args()
    args.stage.mkdir(parents=True)
    print(build_slice(args.target, args.stage.resolve(), args.cache.resolve(), args.offline, args.ndk, args.jobs))


if __name__ == '__main__':
    main()
