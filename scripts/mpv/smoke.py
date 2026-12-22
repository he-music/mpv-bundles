#!/usr/bin/env python3
"""用空输出验证解码和播放控制，并可选写入临时 PCM 测量均衡器。"""
import argparse
from contextlib import ExitStack
import ctypes
import json
import math
from pathlib import Path
import platform
import struct
import sys
import tempfile
import time
import wave


class NativeEvent(ctypes.Structure):
    _fields_ = [("event_id", ctypes.c_int), ("error", ctypes.c_int),
                ("reply_userdata", ctypes.c_uint64), ("data", ctypes.c_void_p)]


class EndFile(ctypes.Structure):
    _fields_ = [("reason", ctypes.c_int), ("error", ctypes.c_int)]


class MpvNode(ctypes.Structure):
    pass


class MpvNodeList(ctypes.Structure):
    _fields_ = [("num", ctypes.c_int), ("values", ctypes.POINTER(MpvNode)),
                ("keys", ctypes.POINTER(ctypes.c_char_p))]


class MpvByteArray(ctypes.Structure):
    _fields_ = [("data", ctypes.c_void_p), ("size", ctypes.c_size_t)]


class MpvNodeValue(ctypes.Union):
    _fields_ = [("int64", ctypes.c_int64), ("list", ctypes.POINTER(MpvNodeList)),
                ("bytes", ctypes.POINTER(MpvByteArray))]


MpvNode._fields_ = [("value", MpvNodeValue), ("format", ctypes.c_int)]
MPV_FORMAT_INT64, MPV_FORMAT_NODE, MPV_FORMAT_NODE_MAP, MPV_FORMAT_BYTE_ARRAY = 4, 6, 8, 9
MPV_ERROR_PROPERTY_UNAVAILABLE = -10


def write_tone(path, frequency, seconds):
    repeats_per_second = math.gcd(frequency, 48000)
    cycle = b"".join(struct.pack("<hh", sample, sample) for sample in (
        int(math.sin(i * math.tau * frequency / 48000) * 1000)
        for i in range(48000 // repeats_per_second)
    ))
    with wave.open(str(path), "wb") as stream:
        stream.setparams((2, 2, 48000, 0, "NONE", "not compressed"))
        stream.writeframes(cycle * (seconds * repeats_per_second))


def samples(directory):
    wav = directory / "synthetic.wav"
    with wave.open(str(wav), "wb") as stream:
        stream.setparams((2, 2, 48000, 0, "NONE", "not compressed"))
        stream.writeframes(b"".join(
            struct.pack("<hh", *([int(math.sin(i * math.tau * 440 / 48000) * 1000)] * 2))
            for i in range(48000 * 6)))
    rate, count, block = 2822400, 2822400 * 6, 4096
    payload = b"\x69" * (((count // 8 + block - 1) // block) * block * 2)
    fmt_value = struct.pack("<IIIIIIQII", 1, 0, 2, 2, rate, 1, count, block, 0)
    fmt = b"fmt " + struct.pack("<Q", 12 + len(fmt_value)) + fmt_value
    data = b"data" + struct.pack("<Q", 12 + len(payload)) + payload
    dsf_size = 28 + len(fmt) + len(data)
    (directory / "synthetic.dsf").write_bytes(
        b"DSD " + struct.pack("<QQQ", 28, dsf_size, 0) + fmt + data)

    def chunk(tag, value):
        return tag + struct.pack(">Q", len(value)) + value + (b"\0" if len(value) % 2 else b"")

    properties = (b"SND " + chunk(b"FS  ", struct.pack(">I", rate))
                  + chunk(b"CHNL", struct.pack(">H", 2) + b"SLFTSRGT")
                  + chunk(b"CMPR", b"DSD " + bytes([14]) + b"not compressed"))
    body = (b"DSD " + chunk(b"FVER", struct.pack(">I", 0x01050000))
            + chunk(b"PROP", properties) + chunk(b"DSD ", b"\x69" * (count // 8 * 2)))
    (directory / "synthetic.dff").write_bytes(chunk(b"FRM8", body))
    return [wav, directory / "synthetic.dsf", directory / "synthetic.dff"]


def load_api(resources):
    names = {"darwin": "libmpv.2.dylib", "linux": "libmpv.so.2", "win32": "libmpv-2.dll"}
    library = (resources / names[sys.platform]).resolve(strict=True)
    api = ctypes.CDLL(str(library), winmode=0x900) if sys.platform == "win32" else ctypes.CDLL(str(library))
    api.mpv_client_api_version.restype = ctypes.c_ulong
    version = api.mpv_client_api_version()
    if version >> 16 != 2 or (version & 0xffff) < 6:
        raise ValueError(f"unsupported client API: {version}")
    api.mpv_create.restype = ctypes.c_void_p
    api.mpv_initialize.argtypes = [ctypes.c_void_p]
    api.mpv_set_option_string.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
    api.mpv_set_property_string.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
    api.mpv_get_property_string.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    api.mpv_get_property_string.restype = ctypes.c_void_p
    api.mpv_get_property.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p]
    api.mpv_free.argtypes = [ctypes.c_void_p]
    api.mpv_command.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_char_p)]
    api.mpv_wait_event.argtypes = [ctypes.c_void_p, ctypes.c_double]
    api.mpv_wait_event.restype = ctypes.POINTER(NativeEvent)
    api.mpv_terminate_destroy.argtypes = [ctypes.c_void_p]
    return api


def check(code):
    if code < 0:
        raise RuntimeError(f"libmpv call failed: {code}")


def exercise(resources, dst_sample=None, ac4_mp4=()):
    api = load_api(resources)
    version = api.mpv_client_api_version()
    handle = api.mpv_create()
    if not handle:
        raise RuntimeError("mpv_create failed")

    def option(key, value):
        check(api.mpv_set_option_string(handle, key.encode(), value.encode()))

    def prop(key, value):
        check(api.mpv_set_property_string(handle, key.encode(), value.encode()))

    def text(key):
        value = api.mpv_get_property_string(handle, key.encode())
        if not value:
            return None
        try:
            return ctypes.string_at(value).decode()
        finally:
            api.mpv_free(value)

    def number(key):
        value = ctypes.c_double()
        result = api.mpv_get_property(handle, key.encode(), 5, ctypes.byref(value))
        return value.value if result >= 0 else None

    def command(*args):
        values = (ctypes.c_char_p * (len(args) + 1))(*[arg.encode() for arg in args], None)
        check(api.mpv_command(handle, values))

    def drain():
        loaded = False
        while True:
            event = api.mpv_wait_event(handle, 0).contents
            if event.event_id == 0:
                return loaded
            if event.event_id == 8:
                loaded = True
            if event.event_id == 7 and event.data:
                # 临时 C 指针只在本次 wait_event 数据有效期内读取。
                ended = ctypes.cast(event.data, ctypes.POINTER(EndFile)).contents
                if ended.reason == 4 or ended.error < 0:
                    raise RuntimeError(f"playback failed: {ended.error}")
            if event.error < 0:
                raise RuntimeError(f"libmpv event failed: {event.error}")

    def wait_for(predicate, label, timeout=15):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            drain()
            if predicate():
                return
            time.sleep(0.01)
        raise TimeoutError(f"timed out after {timeout}s waiting for {label}")

    evidence = {"clientAPI": f"{version >> 16}.{version & 0xffff}", "ao": "null",
                "audible": False, "runtimeOS": sys.platform, "runtimeArchitecture": platform.machine(), "samples": [], "dstRegression": {"executed": bool(dst_sample)}}
    try:
        for key, value in {"config": "no", "load-scripts": "no", "osc": "no", "ytdl": "no",
                           "video": "no", "terminal": "no", "ao": "null", "ao-null-buffer": "0.05",
                           "idle": "yes", "keep-open": "yes", "pause": "yes"}.items():
            option(key, value)
        check(api.mpv_initialize(handle))
        evidence.update(mpvVersion=text("mpv-version"), ffmpegVersion=text("ffmpeg-version"))
        with tempfile.TemporaryDirectory(prefix="mpv-bundle-smoke-") as temporary:
            files = [(file, None) for file in samples(Path(temporary))]
            if dst_sample is not None:
                files.append((Path(dst_sample).resolve(strict=True), "dst"))
            files.extend((Path(file).resolve(strict=True), "ac4") for file in ac4_mp4)
            for sample, expected_codec in files:
                drain()
                prop("pause", "yes")
                command("loadfile", str(sample))
                # 文件载入事件隔离上一首残留属性，不能以 duration 暂可读作为解码成功。
                deadline = time.monotonic() + 15
                while not drain():
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"file-loaded timeout: {sample.suffix}")
                    time.sleep(0.01)
                wait_for(lambda: bool(text("audio-codec-name")), "audio codec")
                codec = text("audio-codec-name")
                if expected_codec and codec != expected_codec:
                    raise RuntimeError(f"expected {expected_codec}, selected codec {codec!r}")
                prop("pause", "no")
                wait_for(lambda: (number("time-pos") or 0) > 0.25, "playback progress")
                prop("pause", "yes")
                time.sleep(0.1)
                paused = number("time-pos")
                time.sleep(0.15)
                drain()
                if paused is None or abs((number("time-pos") or 0) - paused) > 0.1:
                    raise RuntimeError("paused playback clock did not stop")
                command("seek", "1.5", "absolute+exact")
                try:
                    wait_for(lambda: abs((number("time-pos") or 0) - 1.5) < 0.15, "seek")
                except TimeoutError as exc:
                    raise RuntimeError(f"{sample.name} codec={codec} pos={number('time-pos')} seeking={text('seeking')}") from exc
                prop("pause", "no")
                wait_for(lambda: (number("time-pos") or 0) > 1.75, "resume after seek")
                item = {"format": sample.suffix, "codec": codec, "timePos": number("time-pos"),
                        "dstRequired": expected_codec == "dst", "pause": True, "seek": True, "resume": True}
                evidence["samples"].append(item)
                if expected_codec == "dst":
                    evidence["dstRegression"].update(codec=codec, status="passed")
                command("stop")
                wait_for(lambda: text("idle-active") == "yes", "stop")
    finally:
        api.mpv_terminate_destroy(handle)
    if dst_sample is None:
        evidence["dstRegression"]["status"] = "not-executed: no --dst-sample supplied"
    evidence["destroyed"] = True
    return evidence


def measure_equalizer(resources):
    api = load_api(resources)

    def power(source, output, graph):
        handle = api.mpv_create()
        if not handle:
            raise RuntimeError("mpv_create failed")
        try:
            for key, value in {"config": "no", "load-scripts": "no", "video": "no",
                               "terminal": "no", "ao": "pcm", "ao-pcm-file": str(output),
                               "ao-pcm-waveheader": "no", "audio-format": "s16",
                               "audio-samplerate": "48000"}.items():
                check(api.mpv_set_option_string(handle, key.encode(), value.encode()))
            check(api.mpv_initialize(handle))
            check(api.mpv_set_property_string(handle, b"af", graph))
            args = (ctypes.c_char_p * 3)(b"loadfile", str(source).encode(), None)
            check(api.mpv_command(handle, args))
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                event = api.mpv_wait_event(handle, 0.05).contents
                check(event.error)
                if event.event_id == 7 and event.data:
                    ended = ctypes.cast(event.data, ctypes.POINTER(EndFile)).contents
                    if ended.reason != 0 or ended.error < 0:
                        raise RuntimeError(f"PCM render failed: {ended.reason}/{ended.error}")
                    break
            else:
                raise TimeoutError("PCM render timed out")
        finally:
            api.mpv_terminate_destroy(handle)
        pcm = output.read_bytes()
        if len(pcm) < 48000 or len(pcm) % 2:
            raise RuntimeError(f"unexpected PCM length: {len(pcm)}")
        window = pcm[(len(pcm) // 4) & ~1:(len(pcm) * 3 // 4) & ~1]
        return sum(sample * sample for (sample,) in struct.iter_unpack("<h", window)) / (len(window) // 2)

    with tempfile.TemporaryDirectory(prefix="mpv-equalizer-") as temporary:
        directory = Path(temporary)
        tone = directory / "tone.wav"
        with wave.open(str(tone), "wb") as stream:
            stream.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
            stream.writeframes(b"".join(struct.pack("<h", round(2000 * math.sin(i * math.tau / 48)))
                                       for i in range(48000)))
        flat = power(tone, directory / "flat.pcm", b"")
        boost = power(tone, directory / "boost.pcm",
                      b"lavfi=[equalizer=f=1000:t=q:w=1.4142135623730951:g=6,"
                      b"alimiter=limit=0.98:level=false:latency=true]")
        measured = 10 * math.log10(boost / flat)
        if abs(measured - 6) >= 0.05:
            raise RuntimeError(f"expected +6 dB, measured {measured:.3f} dB")
        return {"frequencyHz": 1000, "targetDb": 6, "measuredDb": measured}


def verify_r29(resources):
    api = load_api(resources)
    api.mpv_free_node_contents.argtypes = [ctypes.POINTER(MpvNode)]
    api.mpv_free_node_contents.restype = None
    pcm_symbols = ("create", "write", "finish", "abort", "buffered", "consumed",
                   "state", "release", "release_all")
    for name in pcm_symbols:
        getattr(api, f"mak_pcm_{name}")

    def start(stack, directory, frequency):
        path = directory / f"{frequency}.wav"
        write_tone(path, frequency, seconds=12)
        core = api.mpv_create()
        if not core:
            raise RuntimeError("mpv_create returned NULL")
        stack.callback(api.mpv_terminate_destroy, core)
        for name, value in ((b"config", b"no"), (b"ao", b"null"), (b"vid", b"no"),
                            (b"audio-samplerate", b"48000"), (b"audio-channels", b"stereo")):
            check(api.mpv_set_option_string(core, name, value))
        check(api.mpv_initialize(core))
        args = (ctypes.c_char_p * 3)(b"loadfile", str(path).encode("utf-8"), None)
        check(api.mpv_command(core, args))
        return core

    def text_property(core, name):
        ptr = api.mpv_get_property_string(core, name)
        if not ptr:
            raise RuntimeError(f"r29 property not available: {name}")
        try:
            return ctypes.string_at(ptr).decode()
        finally:
            api.mpv_free(ptr)

    def snapshot(core):
        node = MpvNode()
        err = api.mpv_get_property(core, b"pcm-tap-frame", MPV_FORMAT_NODE, ctypes.byref(node))
        if err == MPV_ERROR_PROPERTY_UNAVAILABLE:
            return None
        check(err)
        try:
            if node.format != MPV_FORMAT_NODE_MAP:
                raise RuntimeError(f"Unexpected PCM tap node format: {node.format}")
            entries = node.value.list.contents
            fields = {entries.keys[i]: entries.values[i] for i in range(entries.num)}
            if set(fields) != {b"sample_rate", b"channels", b"pts_ns", b"samples"}:
                raise RuntimeError(f"Unexpected PCM tap fields: {list(fields)}")
            for key in (b"sample_rate", b"channels", b"pts_ns"):
                if fields[key].format != MPV_FORMAT_INT64:
                    raise RuntimeError(f"Unexpected PCM tap format for {key}")
            rate, channels, pts = (fields[key].value.int64 for key in
                                   (b"sample_rate", b"channels", b"pts_ns"))
            if (rate, channels) != (48000, 2) or pts <= 0:
                raise RuntimeError(f"Unexpected PCM tap metadata: {rate}, {channels}, {pts}")
            payload = fields[b"samples"]
            if payload.format != MPV_FORMAT_BYTE_ARRAY:
                raise RuntimeError("Invalid PCM tap byte array format")
            samples = payload.value.bytes.contents
            if not 0 < samples.size <= 4096 * channels * 4 or samples.size % (channels * 4):
                raise RuntimeError(f"Invalid PCM tap payload size: {samples.size}")
            pcm = struct.unpack(f"={samples.size // 4}f", ctypes.string_at(samples.data, samples.size))
            return pts, pcm[::channels]
        finally:
            api.mpv_free_node_contents(ctypes.byref(node))

    def tone(core, expected, after=0):
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            frame = snapshot(core)
            if frame is not None and frame[0] > after and len(frame[1]) >= 2048:
                pts, pcm = frame
                if not all(math.isfinite(sample) for sample in pcm):
                    raise RuntimeError("PCM tap contains non-finite samples")
                crossings = sum(a <= 0 < b for a, b in zip(pcm, pcm[1:]))
                hz = crossings * 48000 / (len(pcm) - 1)
                if abs(hz - expected) > 35:
                    raise RuntimeError(f"Expected {expected} Hz in one core's PCM tap, got {hz:.1f} Hz")
                return pts, round(hz, 1)
            time.sleep(0.01)
        raise RuntimeError(f"No fresh PCM tap frame for the {expected} Hz core")

    with ExitStack() as stack:
        directory = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="mpv-tap-")))
        a = start(stack, directory, 440)
        version = text_property(a, b"mpv-version")
        if not version.endswith("+r29"):
            raise RuntimeError(f"Unexpected libmpv compatibility stamp: {version}")
        for name in (b"af-command-saves-args", b"af-command-replays-graphs"):
            if text_property(a, name) != "yes":
                raise RuntimeError(f"Missing r29 behavior: {name}")
        a_pts, _ = tone(a, 440)
        with ExitStack() as second_core:
            b = start(second_core, directory, 1760)
            if snapshot(b) is not None:
                raise RuntimeError("A core's first PCM tap read returned another core's data")
            b_pts, _ = tone(b, 1760)
            for _ in range(3):
                a_pts, a_hz = tone(a, 440, after=a_pts)
                b_pts, b_hz = tone(b, 1760, after=b_pts)
        _, a_after_destroy = tone(a, 440, after=a_pts)

    return {"version": version, "pcmInputSymbols": list(pcm_symbols),
            "isolatedTonesHz": [a_hz, b_hz], "firstCoreAfterSecondDestroyedHz": a_after_destroy}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--resources", required=True, type=Path)
    parser.add_argument("--dst-sample", type=Path, help="只读验证显式提供的 DST 压缩 DFF")
    parser.add_argument("--ac4-mp4", type=Path, action="append", default=[])
    parser.add_argument("--verify-equalizer", action="store_true")
    parser.add_argument("--verify-r29", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = exercise(args.resources, args.dst_sample, args.ac4_mp4)
    if args.verify_equalizer:
        result["equalizer"] = measure_equalizer(args.resources)
    if args.verify_r29:
        result["r29"] = verify_r29(args.resources)
    output = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output, encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
