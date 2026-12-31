# QQ 608 Room3D: opt-in macOS research build

This filter adapts the pinned open-source Resonance Audio API to the verified
QQ 608 room configuration. It does not include QQ code, resources, or test PCM.
It uses fixed 512-frame stereo processing, preserves the input duration, and
keeps each reverb instance's phase generator independent.

Set both `HE_MPV_MVERB=1` and `HE_MPV_ROOM80=1`, with CMake 4, Ninja and the
normal macOS build tools available. Run `scripts/mpv/prepare.py --fetch-only`
to cache the pinned sources, then run the same command without
`--fetch-only` (optionally with `--offline`). The local GPLv3 research
profile builds into `prepared-mverb-room80`, not the default cache. The
FFmpeg version marker is `he-qq-room80-v1`. No mpv source changes are needed.

The bundle's rebuild materials contain the exact source archives, source lock,
adapter, phase patch and license notices (PFFFT notices are in its C sources).
Resonance Audio is Apache-2.0; Eigen is built with its upstream
`EIGEN_MPL2_ONLY` setting. This profile is not part of any release lock.
