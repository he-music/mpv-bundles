"""Native audio-only source recipe for pinned libmpv bundles."""
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import sys

import prepare as p

AC4_PATCH = 'ffmpeg-9.1-ac4-experimental-decoder.patch'
AC4_PATCH_SHA256 = '352fe448308552fd1becde00c02bedcf0cdd0bd4aa69be2786bbe2723d355997'
QQ_LIMITER_PATCH = 'ffmpeg-9.1-qq-limiter.patch'
QQ_LIMITER_PATCH_SHA256 = '1cb6f77b2294952743362b241af8fa34870c7ff25a8a80f6dd6d8ecba7e9f8ce'
QQ_LIMITER_VERSION = 'he-qq-limiter-v1'
QQ_AMBIENCE_VERSION = 'he-qq-ambience-v1'
R29_DIR = p.ROOT / 'patches/r29'
AMBIENCE_DIR = p.ROOT / 'patches/ambience'
MVERB_DIR = p.ROOT / 'patches/mverb'
MVERB_VERSION = 'he-mverb-v1'
ROOM80_DIR = p.ROOT / 'patches/room80'
ROOM80_VERSION = 'he-qq-room80-v1'


def register_audio_filter(ffmpeg, name, objects):
    libavfilter = ffmpeg / 'libavfilter'
    for filename, anchor, entry in (
        ('allfilters.c', 'extern const FFFilter ff_af_haas;', f'extern const FFFilter ff_af_{name};'),
        ('Makefile', 'OBJS-$(CONFIG_HAAS_FILTER)                   += af_haas.o',
         f'{f"OBJS-$(CONFIG_{name.upper()}_FILTER)":<43}+= {objects}'),
    ):
        path = libavfilter / filename
        source = path.read_text(encoding='utf-8')
        if source.count(anchor) != 1 or entry in source:
            raise ValueError(f'Unexpected FFmpeg {name} insertion point in {filename}')
        path.write_text(source.replace(anchor, anchor + '\n' + entry), encoding='utf-8')


def install_mverb_filter(ffmpeg):
    libavfilter = ffmpeg / 'libavfilter'
    for name in ('MVerb.h', 'af_hemverb.c', 'hemverb_bridge.cpp', 'hemverb_bridge.h'):
        shutil.copyfile(MVERB_DIR / name, libavfilter / name)
    register_audio_filter(ffmpeg, 'hemverb', 'af_hemverb.o hemverb_bridge.o')


def install_ambience_filter(ffmpeg):
    shutil.copyfile(AMBIENCE_DIR / 'af_heqqambience.c', ffmpeg / 'libavfilter/af_heqqambience.c')
    register_audio_filter(ffmpeg, 'heqqambience', 'af_heqqambience.o')


def apply_r29_patches(sources):
    baseline = json.loads((R29_DIR / 'upstream.json').read_text(encoding='utf-8'))
    for entry in baseline['patches']:
        patch = R29_DIR / entry['file']
        if p.digest(patch) != entry['sha256']:
            raise ValueError(f'Unexpected r29 patch digest: {patch.name}')
        p.apply_archive_patch(sources[entry['component']], patch)
    return baseline


def apply_source_patches(sources):
    patch = p.ROOT / 'patches' / AC4_PATCH
    if p.digest(patch) != AC4_PATCH_SHA256:
        raise ValueError('Unexpected AC-4 patch digest')
    p.apply_archive_patch(sources['ffmpeg'], patch)
    patch = p.ROOT / 'patches' / QQ_LIMITER_PATCH
    if p.digest(patch) != QQ_LIMITER_PATCH_SHA256:
        raise ValueError('Unexpected QQ Limiter patch digest')
    p.apply_archive_patch(sources['ffmpeg'], patch)
    install_ambience_filter(sources['ffmpeg'])
    return apply_r29_patches(sources)

# FFmpeg names compressed DSDIFF audio decoder dst; keep this explicit regression contract.
AUDIO_DECODERS = (
    'aac,aac_fixed,aac_latm,ac3,ac4,adpcm*,alac,als,amrnb,amrwb,ape,atrac1,atrac3,atrac3al,'
    'atrac3p,atrac3pal,atrac9,cook,dca,dolby_e,dsd_lsbf,dsd_lsbf_planar,dsd_msbf,'
    'dsd_msbf_planar,dst,eac3,flac,g723_1,g729,gsm,gsm_ms,iac,imc,mace3,mace6,mlp,mp1,'
    'mp1float,mp2,mp2float,mp3,mp3float,mp3adu,mp3adufloat,mp3on4,mp3on4float,mpc7,mpc8,'
    'nellymoser,opus,pcm*,qcelp,qdm2,qdmc,ralf,s302m,shorten,sipr,speex,tak,truehd,'
    'truespeech,tta,twinvq,vorbis,wavpack,wmalossless,wmapro,wmav1,wmav2,wmavoice'
).split(',')
# abuffer and abuffersink are built in to libavfilter, not configure components.
AUDIO_FILTERS = (
    'acompressor,acontrast,acrusher,adeclick,adeclip,adecorrelate,'
    'adelay,adenorm,aderivative,adrc,adynamicequalizer,adynamicsmooth,aecho,aemphasis,'
    'aeval,aexciter,afade,afftdn,afftfilt,afir,aformat,afreqshift,afwtdn,agate,aiir,aintegral,'
    'alimiter,allpass,amix,amovie,anequalizer,anlmdn,anull,apad,aphaser,aphaseshift,apsyclip,apulsator,'
    'aresample,arnndn,asetrate,asoftclip,asplit,asubboost,asubcut,asupercut,asuperpass,asuperstop,'
    'atempo,atilt,bandpass,bandreject,bass,biquad,channelmap,chorus,compand,'
    'compensationdelay,crossfeed,crystalizer,dcshift,deesser,dialoguenhance,drmeter,'
    'dynaudnorm,earwax,ebur128,equalizer,extrastereo,firequalizer,flanger,haas,hdcd,headphone,heqqambience,highpass,'
    'highshelf,loudnorm,lowpass,lowshelf,mcompand,pan,silenceremove,speechnorm,stereotools,'
    'stereowiden,superequalizer,surround,tiltshelf,treble,tremolo,vibrato,virtualbass,volume'
).split(',')
BASE_PROTOCOLS = 'file,http,httpproxy,tcp,udp,data,pipe,async,cache,crypto,subfile,rtp'.split(',')


def check_native(target, lock):
    system, arch = target.split('/')
    host_system, host_arch = p.host()
    if system != host_system or (system in ('linux', 'windows') and arch != host_arch):
        raise ValueError('Linux/Windows builds require matching native architecture')
    if system == 'windows':
        expected = 'CLANGARM64' if arch == 'arm64' else 'CLANG64'
        if os.environ.get('MSYSTEM') != expected: raise ValueError(f'Windows target requires MSYS2 {expected}')
    if system == 'linux':
        actual = platform.libc_ver()[1]
        if not actual or tuple(map(int, actual.split('.'))) > tuple(map(int, lock['linuxGlibcBaseline'].split('.'))):
            raise ValueError('Build Linux in locked Ubuntu 22.04 / glibc 2.35 container')


def apply_coreaudio_fix(source):
    file = source / 'meson.build'
    before = "if features['coreaudio']\n    dependencies += coreaudio\n"
    after = before + "    sources += files('osdep/utils-mac.c')\n"
    text = file.read_text(encoding='utf-8')
    if text.count(before) != 1 or after in text: raise ValueError('CoreAudio patch context mismatch')
    file.write_text(text.replace(before, after), encoding='utf-8')


def ffmpeg_options(prefix, cflags, ldflags, system, *, mverb=False, room80=False):
    filters = (*AUDIO_FILTERS, *(['hemverb'] if mverb else []), *(['heroom80'] if room80 else []))
    version = '-'.join((QQ_LIMITER_VERSION, QQ_AMBIENCE_VERSION,
                        *([MVERB_VERSION] if mverb else []), *([ROOM80_VERSION] if room80 else [])))
    protocols = BASE_PROTOCOLS + (['https', 'tls'] if system in ('darwin', 'ios', 'android') else [])
    options = [
        f'--prefix={prefix}', f'--libdir={prefix / "lib"}', '--enable-static', '--disable-shared',
        '--enable-pic', '--disable-autodetect', '--enable-gpl' if mverb else '--disable-gpl', '--disable-nonfree',
        '--disable-programs', '--disable-doc', '--disable-debug', '--enable-network',
        '--disable-avdevice', '--disable-encoders', '--disable-muxers', '--disable-hwaccels',
        '--disable-videotoolbox', '--disable-audiotoolbox', '--disable-x86asm',
        '--disable-v4l2-m2m', '--disable-vaapi', '--disable-vdpau', '--disable-vulkan',
        '--disable-decoders', '--enable-decoder=' + ','.join(AUDIO_DECODERS), '--enable-demuxers',
        '--disable-protocols', '--enable-protocol=' + ','.join(protocols),
        '--disable-filters', '--enable-filter=' + ','.join(filters),
        '--extra-cflags=' + cflags, '--extra-ldflags=' + ldflags,
        '--extra-version=' + version,
    ]
    if mverb:
        options += ['--enable-version3',
                    '--extra-cxxflags=' + cflags,
                    '--extra-libs=' + ('-lheroom80 ' if room80 else '') +
                    ('-lc++' if system in ('darwin', 'windows') else '-lstdc++')]
    if system == 'darwin':
        options += ['--enable-securetransport', '--enable-libxml2', '--enable-small', '--enable-lto=thin']
    elif system == 'ios':
        options += ['--enable-securetransport', '--enable-libxml2', '--enable-small']
    elif system == 'android':
        options += ['--enable-openssl', '--enable-libxml2', '--enable-jni', '--enable-small']
    return options


def validate_ffmpeg_config(source, system, *, mverb=False, room80=False):
    config = (source / 'config.h').read_text(encoding='utf-8')
    config += '\n' + (source / 'config_components.h').read_text(encoding='utf-8')
    defines = dict(re.findall(r'^#define CONFIG_(\w+) ([01])$', config, re.M))
    required = {f'{name.upper()}_DECODER': '1' for name in AUDIO_DECODERS if not name.endswith('*')}
    required.update({f'{name.upper()}_FILTER': '1' for name in AUDIO_FILTERS})
    required.update({f'{name.upper()}_PROTOCOL': '1' for name in BASE_PROTOCOLS})
    required.update(IFF_DEMUXER='1', HLS_DEMUXER='1', GPL='0', NONFREE='0')
    if mverb:
        required.update(GPL='1', GPLV3='1', HEMVERB_FILTER='1')
    if room80:
        required.update(HEROOM80_FILTER='1')
    network = '1' if system in ('darwin', 'ios', 'android') else '0'
    required.update(HTTPS_PROTOCOL=network, TLS_PROTOCOL=network, DASH_DEMUXER=network)
    if system in ('darwin', 'ios'):
        required.update(SECURETRANSPORT='1', LIBXML2='1', SMALL='1')
    elif system == 'android':
        required.update(OPENSSL='1', LIBXML2='1', JNI='1', SMALL='1')
    invalid = [f'CONFIG_{name}={value} (got {defines.get(name, "missing")})'
               for name, value in required.items() if defines.get(name) != value]
    if invalid:
        raise ValueError('Unexpected FFmpeg configuration: ' + ', '.join(invalid))


def darwin_sdk_libxml2(sdk, pkgconfig):
    include = sdk / 'usr/include/libxml2'
    header = (include / 'libxml/xmlversion.h').read_text(encoding='utf-8')
    version = re.search(r'^#define LIBXML_DOTTED_VERSION "([\d.]+)"$', header, re.M)
    if not version or not (sdk / 'usr/lib/libxml2.tbd').is_file():
        raise ValueError(f'SDK libxml2 headers or link stub not found: {sdk}')
    # Xcode supplies the headers and system-library stub but no pkg-config file.
    pkgconfig.write_text(
        f'Name: SDK libxml2\nDescription: macOS SDK libxml2\nVersion: {version[1]}\n'
        f'Cflags: -I"{include.as_posix()}"\nLibs: -lxml2\n', encoding='utf-8')


def apply_darwin_mpv_exports(source):
    headers = [*(source / 'include/mpv').glob('*.h'), *source.glob('stream/mak_pcm.h')]
    exports = sorted({f'_{name}' for header in headers
                      for name in re.findall(r'^MPV_EXPORT\s+[^\n(]*\b((?:mpv|mak_pcm)_\w+)\(',
                                             header.read_text(encoding='utf-8'), re.M)})
    if not exports:
        raise ValueError('No public libmpv symbols found in pinned headers')
    (source / 'libmpv-darwin.exports').write_text('\n'.join(exports) + '\n', encoding='utf-8')
    file = source / 'meson.build'
    before = "link_args: cc.get_supported_link_arguments(['-Wl,-Bsymbolic']),"
    after = ("link_args: ['-Wl,-dead_strip', '-Xlinker', '-exported_symbols_list',\n"
             "                             '-Xlinker', meson.current_source_dir() / 'libmpv-darwin.exports'],\n"
             "                 link_depends: files('libmpv-darwin.exports'),")
    text = file.read_text(encoding='utf-8')
    if text.count(before) != 1:
        raise ValueError('libmpv linker arguments patch context mismatch')
    file.write_text(text.replace(before, after), encoding='utf-8')
    return exports


def validate_darwin_mpv_compiler_options(build_dir):
    commands = json.loads((build_dir / 'compile_commands.json').read_text(encoding='utf-8'))
    if not commands:
        raise ValueError('No Darwin libmpv compile commands')
    for entry in commands:
        options = shlex.split(entry['command'])
        optimization = [option for option in options if option.startswith('-O')]
        if optimization[-1:] != ['-Os'] or '-flto=thin' not in options:
            raise ValueError(f'Darwin libmpv compile command lacks effective -Os or ThinLTO: {entry["file"]}')


def materials(output, sources, archives, lock, *, mverb=False, room80=False):
    for name, source in sources.items():
        folder = output / 'licenses' / name; folder.mkdir(parents=True)
        for relative in lock['sources'][name]['licenses']: shutil.copy2(source / relative, folder / Path(relative).name)
    source_dir = output / 'sources'; source_dir.mkdir()
    for archive in archives.values(): shutil.copy2(archive, source_dir / archive.name)
    shutil.copy2(p.LOCK, output / 'sources.lock.json')
    scripts = output / 'rebuild/scripts/mpv'; scripts.mkdir(parents=True)
    for name in ('prepare.py', 'build.py', 'smoke.py', 'audit_linux.py', 'pe.py', 'windows_runtime.py', 'windows-runtimes.lock.json', 'sources.lock.json'): shutil.copy2(Path(__file__).with_name(name), scripts / name)
    shutil.copy2(p.ROOT / 'requirements-build.txt', output / 'rebuild/requirements-build.txt')
    shutil.copy2(p.ROOT / 'LICENSES.md', output / 'rebuild/LICENSES.md')
    shutil.copy2(p.ROOT / 'LICENSE', output / 'rebuild/LICENSE')
    patches = output / 'rebuild/patches'; patches.mkdir()
    shutil.copy2(p.ROOT / 'patches' / AC4_PATCH, patches / AC4_PATCH)
    shutil.copy2(p.ROOT / 'patches' / QQ_LIMITER_PATCH, patches / QQ_LIMITER_PATCH)
    shutil.copytree(R29_DIR, patches / R29_DIR.name)
    shutil.copytree(AMBIENCE_DIR, patches / AMBIENCE_DIR.name)
    if mverb:
        shutil.copytree(MVERB_DIR, patches / MVERB_DIR.name)
    if room80:
        shutil.copytree(ROOM80_DIR, patches / ROOM80_DIR.name)
        shutil.copy2(MVERB_DIR / 'README.md', output / 'licenses/MVerb.md')
        shutil.copy2(sources['ffmpeg'] / 'COPYING.GPLv3', output / 'licenses/MVerb-GPL-3.0.txt')
    shutil.copy2(R29_DIR / 'LICENSE', output / 'licenses/libmpv-scripts-BSD-3-Clause.txt')
    shutil.copy2(p.ROOT / 'LICENSES.md', output / 'licenses/NOTICES.md')
    if p.host()[0] == 'windows':
        mingw = os.environ.get('MINGW_PREFIX')
        if not mingw:
            raise ValueError('Missing MSYS2 MINGW_PREFIX')
        native_prefix = Path(p.run(['cygpath', '-m', mingw], capture=True).strip())
        notices = native_prefix / 'share/licenses'
        if not notices.is_dir() or not any(notices.rglob('*')):
            raise ValueError('Missing Windows toolchain license materials')
        shutil.copytree(notices, output / 'licenses/windows-toolchain')


def install_room80_filter(ffmpeg, sources, prefix, work, env, jobs, execute):
    resonance = sources['resonance']
    p.apply_archive_patch(resonance, ROOM80_DIR / 'instance-phase.patch')
    build = work / 'room80-build'
    execute(['cmake', '-S', resonance, '-B', build, '-G', 'Ninja',
             '-DCMAKE_BUILD_TYPE=Release', '-DCMAKE_POLICY_VERSION_MINIMUM=3.5',
             '-DBUILD_RESONANCE_AUDIO_API=ON', '-DCMAKE_POSITION_INDEPENDENT_CODE=ON',
             '-DCMAKE_OSX_ARCHITECTURES=' + shlex.split(env['CC'])[-1],
             '-DCMAKE_OSX_DEPLOYMENT_TARGET=' + env['MACOSX_DEPLOYMENT_TARGET'],
             '-DCMAKE_OSX_SYSROOT=' + env['SDKROOT'],
             '-DEIGEN3_DIR=' + str(sources['eigen']), '-DPFFFT_DIR=' + str(sources['pffft'])])
    execute(['cmake', '--build', build, '--target', 'ResonanceAudioStatic', '-j', str(jobs)])
    bridge = build / 'room80_bridge.o'
    execute([*shlex.split(env['CXX']), *shlex.split(env['CXXFLAGS']), '-std=c++14', '-DEIGEN_MPL2_ONLY',
             '-I', resonance, '-I', resonance / 'resonance_audio', '-I', sources['eigen'],
             '-c', ROOM80_DIR / 'room80_bridge.cc', '-o', bridge])
    execute(['xcrun', 'libtool', '-static', '-o', prefix / 'lib/libheroom80.a', bridge,
             build / 'resonance_audio/libResonanceAudioStatic.a'])
    shutil.copyfile(ROOM80_DIR / 'af_heroom80.c', ffmpeg / 'libavfilter/af_heroom80.c')
    register_audio_filter(ffmpeg, 'heroom80', 'af_heroom80.o')


def source_build(target, stage, cache, lock, offline, jobs):
    check_native(target, lock)
    system, arch = target.split('/')
    room80 = p.room80_enabled(target)
    if room80:
        lock = {**lock, 'sources': {**lock['sources'], **p.room80_sources()}}
    tools = ['meson', 'ninja', 'make'] + (['clang', 'clang++', 'llvm-ar', 'llvm-strip', 'bash', 'cygpath'] if system == 'windows' else ['cc', 'c++'])
    if room80:
        tools.append('cmake')
    for tool in tools:
        if not shutil.which(tool): raise ValueError(f'Missing build tool: {tool}')
    archives = {name: p.fetch(entry, cache, offline) for name, entry in lock['sources'].items()}
    work = stage / 'work'; sources = {name: p.extract(file, work / name, lock['sources'][name]['root']) for name, file in archives.items()}
    baseline = apply_source_patches(sources)
    prefix = (stage / 'prefix').resolve(); prefix.mkdir()
    env = dict(os.environ, PKG_CONFIG_PATH='', PKG_CONFIG_LIBDIR=(prefix / 'lib/pkgconfig').as_posix(), CFLAGS='-O2 -fPIC', CXXFLAGS='-O2 -fPIC', LDFLAGS='', SOURCE_DATE_EPOCH='1793836800')
    cross_options, ffmpeg_cross = [], []
    if system == 'darwin':
        sdk = Path(env.get('SDKROOT') or p.run(['xcrun', '--sdk', 'macosx', '--show-sdk-path'], capture=True).strip())
        apple_arch = 'arm64' if arch == 'arm64' else 'x86_64'; env.update(CC=f'clang -arch {apple_arch}', CXX=f'clang++ -arch {apple_arch}', MACOSX_DEPLOYMENT_TARGET='11.0', SDKROOT=str(sdk))
        env['CFLAGS'] += f' -arch {apple_arch} -mmacosx-version-min=11.0'; env['CXXFLAGS'] += f' -arch {apple_arch} -mmacosx-version-min=11.0'; env['LDFLAGS'] = f'-arch {apple_arch} -mmacosx-version-min=11.0'
    elif system == 'linux':
        triplet = 'aarch64-linux-gnu' if arch == 'arm64' else 'x86_64-linux-gnu'; env['PKG_CONFIG_LIBDIR'] += f':/usr/lib/{triplet}/pkgconfig:/usr/share/pkgconfig'
    else:
        env.update(CC='clang', CXX='clang++', AR='llvm-ar', RANLIB='llvm-ranlib', CFLAGS='-O2', CXXFLAGS='-O2', LDFLAGS='-static -static-libgcc'); env['SHELL'] = '/usr/bin/bash'
    env['LDFLAGS'] += f' -L"{(prefix / "lib").as_posix()}"'
    commands = []
    def execute(args, cwd=None, custom_env=None):
        commands.append(p.command_args(args)); return p.run(args, cwd, custom_env or env)
    tool_env = {**env, 'CC': 'clang' if system == 'windows' else 'cc', 'CXX': 'clang++' if system == 'windows' else 'c++', 'CFLAGS': '-O2', 'CXXFLAGS': '-O2', 'LDFLAGS': '', 'CPPFLAGS': '-DPKGCONFIG_IS_STATIC' if system == 'windows' else ''}
    execute([sources['pkgconf'] / 'configure', f'--prefix={prefix}', '--disable-shared'], sources['pkgconf'], tool_env); execute(['make', f'-j{jobs}'], sources['pkgconf'], tool_env); execute(['make', 'install'], sources['pkgconf'], tool_env)
    if system == 'windows':
        pkgconf = prefix / 'bin/pkgconf.exe'; env['PKG_CONFIG'] = pkgconf.as_posix(); native = stage / 'windows-native.ini'; native.write_text("[binaries]\nc = 'clang'\ncpp = 'clang++'\nar = 'llvm-ar'\nstrip = 'llvm-strip'\npkg-config = ['" + pkgconf.as_posix() + "', '--static']\n", encoding='utf-8'); cross_options = ['--native-file', native]; ffmpeg_cross = ['--target-os=mingw32', '--arch=' + ('aarch64' if arch == 'arm64' else 'x86_64'), '--cc=clang', '--cxx=clang++', '--ar=llvm-ar', '--ranlib=llvm-ranlib', '--nm=llvm-nm', '--pkg-config=' + env['PKG_CONFIG'], '--pkg-config-flags=--static']
    else:
        wrapper = prefix / 'bin/mpv-pkg-config'; wrapper.write_text('#!/bin/sh\nexec "' + str(prefix / 'bin/pkgconf') + '" --static "$@"\n', encoding='utf-8'); wrapper.chmod(0o755); env['PKG_CONFIG'] = str(wrapper)
        if system == 'darwin' and arch != p.host()[1]:
            cross = stage / 'cross.ini'; cross.write_text("[binaries]\nc = ['clang', '-arch', '" + apple_arch + "']\ncpp = ['clang++', '-arch', '" + apple_arch + "']\nobjc = ['clang', '-arch', '" + apple_arch + "']\nobjcpp = ['clang++', '-arch', '" + apple_arch + "']\nar = 'ar'\nstrip = 'strip'\npkg-config = '" + str(wrapper) + "'\n[host_machine]\nsystem = 'darwin'\ncpu_family = '" + apple_arch + "'\ncpu = '" + apple_arch + "'\nendian = 'little'\n[properties]\nneeds_exe_wrapper = true\n", encoding='utf-8'); cross_options = ['--cross-file', cross]; ffmpeg_cross = ['--enable-cross-compile', '--target-os=darwin', '--arch=' + apple_arch]
    def meson(name, options):
        build = work / (name + '-build')
        execute(['meson', 'setup', build, sources[name], f'--prefix={prefix}', '--libdir=lib', '--buildtype=release', '--default-library=static', '--wrap-mode=nodownload', '-Db_staticpic=true', '-Db_lundef=true', '-Dauto_features=disabled', *cross_options, *options])
        if name == 'mpv' and system == 'darwin':
            validate_darwin_mpv_compiler_options(build)
        execute(['meson', 'compile', '-C', build, f'-j{jobs}'])
        execute(['meson', 'install', '-C', build])
    # 保留 Lua 选项以兼容 HE-Music；实例以 load-scripts=no 关闭自动加载。
    lua = sources['lua']
    execute(['make', '-C', lua / 'src', 'liblua.a', 'CC=' + env.get('CC', 'cc'),
             'MYCFLAGS=' + env['CFLAGS'] + (' -DLUA_USE_WINDOWS' if system == 'windows' else ''),
             'AR=' + ('llvm-ar rcu' if system == 'windows' else 'ar rcu'),
             'RANLIB=' + env.get('RANLIB', 'ranlib')], lua)
    shutil.copy2(lua / 'src/liblua.a', prefix / 'lib/liblua.a')
    shutil.copytree(lua / 'src', prefix / 'include/lua5.2',
                    ignore=shutil.ignore_patterns('*.c', '*.o', '*.a', 'Makefile'))
    (prefix / 'lib/pkgconfig/lua52.pc').write_text(
        f'prefix={prefix.as_posix()}\nlibdir=${{prefix}}/lib\nincludedir=${{prefix}}/include/lua5.2\n'
        'Name: Lua\nDescription: Lua 5.2\nVersion: 5.2.4\nLibs: -L${libdir} -llua'
        + ('' if system == 'windows' else ' -lm') + '\nCflags: -I${includedir}\n', encoding='utf-8')
    meson('freetype', ['-Dharfbuzz=disabled', '-Dzlib=disabled']); meson('fribidi', ['-Ddocs=false', '-Dbin=false', '-Dtests=false']); meson('harfbuzz', ['-Dfreetype=enabled', '-Dtests=disabled', '-Dutilities=disabled']); meson('libass', ['-Drequire-system-font-provider=false'])
    shutil.copytree(sources['fast_float'] / 'include/fast_float', sources['libplacebo'] / '3rdparty/fast_float/include/fast_float', dirs_exist_ok=True); shutil.copytree(sources['vulkan-headers'] / 'include', prefix / 'include', dirs_exist_ok=True); env['CFLAGS'] += f' -I"{(prefix / "include").as_posix()}"'; env['CXXFLAGS'] += f' -I"{(prefix / "include").as_posix()}"'; meson('libplacebo', ['-Ddemos=false', '-Dtests=false', '-Dbench=false', '-Dfuzz=false'])
    if system == 'darwin':
        darwin_sdk_libxml2(sdk, prefix / 'lib/pkgconfig/libxml-2.0.pc')
        ffmpeg_cross += ['--pkg-config=' + env['PKG_CONFIG']]
    ffmpeg = sources['ffmpeg']
    mverb = os.environ.get('HE_MPV_MVERB') == '1'
    if mverb:
        install_mverb_filter(ffmpeg)
    if room80:
        install_room80_filter(ffmpeg, sources, prefix, work, env, jobs, execute)
    execute([ffmpeg / 'configure', *ffmpeg_options(prefix, env['CFLAGS'], env['LDFLAGS'], system, mverb=mverb, room80=room80), *ffmpeg_cross], ffmpeg)
    validate_ffmpeg_config(ffmpeg, system, mverb=mverb, room80=room80)
    execute(['make', f'-j{jobs}'], ffmpeg); execute(['make', 'install'], ffmpeg)
    if room80:
        env['LDFLAGS'] += ' -lheroom80'
    env['LDFLAGS'] += ' -lc++' if system in ('darwin', 'windows') else ' -lstdc++'
    if system == 'windows':
        link_map = stage / 'mpv-link.map'
        env['LDFLAGS'] += f' -Wl,-Map,"{link_map.as_posix()}"'
        env['LDFLAGS'] += f' -Wl,--reproduce="{link_map.with_suffix(".repro.tar").as_posix()}"'
    adjustments = []
    mpv_options = ['--default-library=shared', '-Dgpl=' + str(mverb).lower(), '-Dcplayer=false', '-Dlibmpv=true', '-Dbuild-date=false', '-Dlua=lua52', '-Dgl=disabled', '-Dmanpage-build=disabled'] + (['-Dcoreaudio=enabled'] if system == 'darwin' else ['-Dwasapi=enabled', '-Dwin32-threads=enabled'] if system == 'windows' else ['-Dpulse=enabled'])
    if system == 'darwin':
        mpv = sources['mpv']
        apply_coreaudio_fix(mpv)
        exports = apply_darwin_mpv_exports(mpv)
        adjustments = [{'file': name, 'resultSHA256': p.digest(mpv / name)}
                       for name in ('meson.build', 'libmpv-darwin.exports')]
        mpv_options += ['-Db_lto=true', '-Db_lto_mode=thin']
        # mpv's project -O3 follows Meson's optimization flags; the user flags are last.
        for key in ('CFLAGS', 'CXXFLAGS'):
            env[key] = env[key].replace('-O2 ', '-Os ', 1)
    meson('mpv', mpv_options)
    output = stage / 'mpv'; output.mkdir(); filename = p.LIBRARIES[system]; shutil.copy2((prefix / ('bin' if system == 'windows' else 'lib') / filename).resolve(), output / filename)
    if system == 'darwin':
        actual_exports = p.run(['nm', '-gjU', output / filename], capture=True).splitlines()
        if sorted(actual_exports) != exports:
            raise ValueError('Darwin libmpv exports do not match the public headers')
        execute(['install_name_tool', '-id', '@loader_path/libmpv.2.dylib', output / filename])
        execute(['codesign', '--force', '--sign', '-', output / filename])
        execute(['codesign', '--verify', '--strict', output / filename])
    else: execute(['llvm-strip' if system == 'windows' else 'strip', '--strip-unneeded', output / filename])
    runtime_dlls = []
    if system == 'windows':
        from pe import imports, is_system_dll
        pending = [output / filename]
        native_prefix = Path(p.run(['cygpath', '-m', os.environ['MINGW_PREFIX']], capture=True).strip())
        search = [prefix / 'bin', native_prefix / 'bin']
        while pending:
            for dependency in imports(pending.pop()):
                if is_system_dll(dependency) or (output / dependency).exists():
                    continue
                matches = [folder / dependency for folder in search if (folder / dependency).is_file()]
                if not matches:
                    raise ValueError(f'Missing compiler runtime DLL: {dependency}')
                source = matches[0]
                shutil.copy2(source, output / dependency)
                runtime_dlls.append({'name': dependency, 'source': str(source), 'sha256': p.digest(source)})
                pending.append(output / dependency)
        p.atomic_json(output / 'runtime-dlls.json', runtime_dlls)
    materials(output, sources, archives, lock, mverb=mverb, room80=room80); config_dir = output / 'build-config'; config_dir.mkdir()
    for name in ('freetype', 'fribidi', 'harfbuzz', 'libass', 'libplacebo', 'mpv'):
        folder = config_dir / name; folder.mkdir(); shutil.copy2(work / (name + '-build') / 'meson-info/intro-buildoptions.json', folder / 'options.json'); shutil.copy2(work / (name + '-build') / 'meson-logs/meson-log.txt', folder / 'meson-log.txt')
    toolchain = {'compiler': p.run(['clang' if system == 'windows' else 'cc', '--version'], capture=True), 'python': sys.version}
    if system == 'windows': toolchain.update(msystem=os.environ['MSYSTEM'], runnerImage=os.environ.get('ImageVersion', 'unknown'), packages=p.run(['pacman', '-Q'], capture=True), packageMetadata=p.run(['pacman', '-Qi'], capture=True), runtimeSourceStatus='pending-toolchain-runtime-review'); shutil.copy2(native, config_dir / 'windows-native.ini')
    elif system == 'darwin': toolchain['sdk'] = p.run(['xcrun', '--show-sdk-version'], env=env, capture=True)
    else: toolchain['systemPackages'] = p.run(['dpkg-query', '-W', '-f=${Package}=${Version}\\n', 'libc6', 'libpulse0', 'libstdc++6'], capture=True)
    p.atomic_json(config_dir / 'toolchain.json', toolchain); shutil.copy2(ffmpeg / 'config.h', config_dir / 'ffmpeg-config.h'); shutil.copy2(ffmpeg / 'config_components.h', config_dir / 'ffmpeg-config_components.h'); shutil.copy2(ffmpeg / 'ffbuild/config.mak', config_dir / 'ffmpeg-config.mak'); p.atomic_json(config_dir / 'commands.json', commands); p.atomic_json(config_dir / 'mpv-source-adjustments.json', adjustments)
    p.atomic_json(output / 'build-info.json', {'target': target, 'host': platform.platform(), 'commit': os.environ.get('GITHUB_SHA', 'local'), 'repository': os.environ.get('GITHUB_REPOSITORY', 'he-music/mpv-bundles'), 'runID': os.environ.get('GITHUB_RUN_ID', 'local'), 'audioOnly': True, 'scripts': 'supported; automatic loading disabled by consumers', 'dstDecoder': True})
    p.atomic_json(config_dir / 'libmpv-compatibility.json', baseline)
    runtime_details = {}
    if system == 'windows':
        from windows_runtime import capture_link_evidence, complete_materials
        capture_link_evidence(link_map, prefix, native_prefix, output)
        review = complete_materials(output, target, cache, offline)
        runtime_details = {'correspondingSourceStatus': review['correspondingSourceStatus'],
                           'windowsRuntimeReview': 'windows-runtime-review.json'}
    if system == 'linux':
        from audit_linux import audit
        p.atomic_json(output / 'linux-audit.json', audit(output, target, lock['linuxGlibcBaseline']))
    return output, {'kind': 'source', 'audioOnly': True, 'scripts': 'supported; automatic loading disabled by consumers', 'dstDecoder': True, 'mverb': mverb, 'runtimeArchitecture': arch, 'correspondingSourceStatus': 'pending-toolchain-runtime-review' if system == 'windows' else 'project-fixed-sources', **runtime_details, 'linuxBuildImage': lock['linuxBuildImage'] if system == 'linux' else None}
