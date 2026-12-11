"""Install the signed MSYS2 packages matching the Windows runtime source lock."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory


POLICY = Path(__file__).with_name('windows-runtimes.lock.json')
TARGETS = {'windows/amd64': ('CLANG64', 'clang64'), 'windows/arm64': ('CLANGARM64', 'clangarm64')}
LLVM_TOOLS = ('clang', 'clang-libs', 'lld', 'llvm', 'llvm-libs', 'llvm-tools')
SIGNATURE_CONFIG = '[options]\nSigLevel = Required TrustedOnly\nLocalFileSigLevel = Required TrustedOnly\n'
ALLOW_CONFLICT_REMOVAL = ('--ask', '4')  # ALPM_QUESTION_CONFLICT_PKG


def package_plan(target, policy):
    msystem, repository = TARGETS[target]
    arch = target.split('/')[1]
    prefix = policy['architectures'][arch]['packagePrefix']
    versions = dict(policy['packageVersions'])
    for tool in LLVM_TOOLS:
        versions[tool] = versions['compiler-rt']
    return msystem, repository, {prefix + name: version for name, version in versions.items()}


def install(target, policy):
    msystem, repository, packages = package_plan(target, policy)
    if os.environ.get('MSYSTEM') != msystem:
        raise ValueError(f'{target} requires an MSYS2 {msystem} shell')
    pacman_path = shutil.which('pacman.exe')
    if not pacman_path:
        raise ValueError('MSYS2 pacman.exe is missing from PATH')
    pacman = Path(pacman_path).resolve()
    curl = pacman.with_name('curl.exe')

    def installed():
        output = subprocess.check_output([pacman, '-Q'], text=True)
        return dict(line.split() for line in output.splitlines())

    current = installed()
    prefix = policy['architectures'][target.split('/')[1]]['packagePrefix']
    split_runtime = prefix + 'libc++-runtime'
    missing = {pkg: version for pkg, version in packages.items() if current.get(pkg) != version}
    with TemporaryDirectory(prefix='mpv-windows-toolchain-') as tmp:
        archives = []
        for package, version in missing.items():
            archive = f'{package}-{version}-any.pkg.tar.zst'
            url = f'https://repo.msys2.org/mingw/{repository}/{archive}'
            for suffix in ('', '.sig'):
                subprocess.run([curl, '--fail', '--silent', '--show-error', '--location', '--retry', '3',
                                '--proto', '=https', '--proto-redir', '=https', '--output', archive + suffix,
                                url + suffix], cwd=tmp, check=True)
            archives.append('./' + archive)
        if archives:
            # Use the runner's MSYS2 keyring; require signatures for local archives too.
            config = 'pacman-signatures.conf'
            (Path(tmp) / config).write_text(SIGNATURE_CONFIG, encoding='ascii', newline='\n')
            # Locked libc++ provides cc-libs itself, before the runtime became a separate package.
            replace = ALLOW_CONFLICT_REMOVAL if split_runtime in current else ()
            subprocess.run([pacman, '--config', './' + config, '-U', '--noconfirm', *replace, *archives],
                           cwd=tmp, check=True)

    updated = installed()
    unexpected = current.keys() - updated.keys() - {split_runtime}
    if unexpected or split_runtime in updated:
        raise ValueError(f'Unexpected package removals or split runtime still installed: {sorted(unexpected)}')
    for package, version in packages.items():
        if updated.get(package) != version:
            raise ValueError(f'Expected {package} {version}, found {updated.get(package)!r}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target', required=True, choices=tuple(TARGETS))
    args = parser.parse_args()
    install(args.target, json.loads(POLICY.read_text(encoding='utf-8')))
