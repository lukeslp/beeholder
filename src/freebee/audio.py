"""Reuse FreeBee AAC parsing/Whisper; preserve raw input and report its fragments."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import os
from pathlib import Path
import time

import av

from beekit.audio import AdtsReassembler, adts_sample_rate


def complete_audio(source: Path, target: Path):
    if source.resolve() == target.resolve():
        raise ValueError("Keep the raw recording separate")
    parser = AdtsReassembler(skip_frames=0)
    total = written = frames = 0
    duration = 0.0
    with source.open("rb") as src, target.open("wb") as dst:
        os.chmod(target, 0o600)
        while data := src.read(65536):
            total += len(data)
            for frame in parser.feed(data):
                rate = adts_sample_rate(frame)
                if not rate:
                    raise ValueError("Invalid AAC sample rate")
                dst.write(frame); written += len(frame); frames += 1
                duration += 1024 * ((frame[6] & 3) + 1) / rate
    return {"raw_bytes": total, "complete_bytes": written, "complete_frames": frames,
            "resync_discarded_bytes": parser.resync_bytes,
            "partial_tail_bytes": total - written - parser.resync_bytes,
            "duration_seconds": round(duration, 6)}


def complete_bytes(raw):
    """Count fragments and return complete ADTS in memory; raw remains encrypted."""
    parser = AdtsReassembler(skip_frames=0)
    frames = list(parser.feed(raw))
    clean = b"".join(frames)
    duration = sum(1024 * ((f[6] & 3)+1) / adts_sample_rate(f) for f in frames)
    return clean, {"raw_bytes":len(raw),"complete_bytes":len(clean),"complete_frames":len(frames),
        "resync_discarded_bytes":parser.resync_bytes,"partial_tail_bytes":len(raw)-len(clean)-parser.resync_bytes,
        "duration_seconds":round(duration,6)}


SAMPLE_RATE = 16000
WINDOW_SAMPLES = SAMPLE_RATE * 30
DECODER_VERSION = "source-pcm-v2/av-" + av.__version__ + "/codec-" + ".".join(map(str, av.library_versions["libavcodec"]))


class UndecodableAudio(ValueError):
    def __init__(self, info):
        super().__init__("No decodable AAC audio; raw recording preserved")
        self.info = dict(info)


@dataclass(frozen=True)
class PCMWindow:
    sample_offset: int
    data: bytes

    @property
    def offset(self):
        return self.sample_offset / SAMPLE_RATE

    def samples(self):
        import numpy as np
        return np.frombuffer(self.data, dtype="<i2").astype(np.float32) / 32768.0


def file_blocks(path, size=65536):
    with Path(path).open("rb") as source:
        while block := source.read(size):
            yield block


class PCMStream:
    """Bounded ADTS -> source-timed PCM. Unknown byte loss has no invented duration.

    Each complete ADTS packet contributes its header-derived sample duration.
    Rejected payloads become explicit silence. Resampling sees those silent input
    frames too, so its filter delay cannot compress a gap. Only PCM windows and a
    bounded diagnostic ledger are retained; decoded AV frames are released.
    """
    def __init__(self, blocks, authorize=None):
        self.blocks = blocks
        self.authorize = authorize
        self.info = {"raw_bytes": 0, "complete_bytes": 0, "complete_frames": 0,
                     "decoded_frames": 0, "skipped_packets": 0, "unusable_header_frames": 0,
                     "resync_discarded_bytes": 0, "partial_tail_bytes": 0,
                     "duration_seconds": 0.0, "decoded_duration_seconds": 0.0,
                     "undecodable_duration_seconds": 0.0, "gaps": [],
                     "unknown_loss": False, "resample_alignment_events": 0,
                     "resample_alignment_samples": 0, "timeline": "retained-framed-audio",
                     "decoder_version": DECODER_VERSION}
        self._used = False

    def __iter__(self):
        from fractions import Fraction
        if self._used:
            raise RuntimeError("PCM stream can only be consumed once")
        self._used = True
        parser = AdtsReassembler(skip_frames=0)
        ctx = av.CodecContext.create("aac", "r")
        resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
        pending = bytearray()
        clock = Fraction(0)
        decoded_time = Fraction(0)
        emitted = 0
        resampler_shape = None

        def append(outputs):
            for output in outputs:
                pending.extend(output.to_ndarray().astype("<i2", copy=False).tobytes())

        def align(source_time):
            # Each flushed resampler can round by one output sample. Align at
            # the boundary so many format/rate changes cannot accumulate drift.
            expected = round(source_time * SAMPLE_RATE)
            actual = emitted + len(pending) // 2
            adjustment = expected - actual
            if abs(adjustment) > 1 or adjustment < 0 and not pending:
                raise ValueError("Decoded audio duration does not match framed source")
            if adjustment > 0: pending.extend(bytes(2))
            elif adjustment < 0: del pending[-2:]
            if adjustment:
                self.info["resample_alignment_events"] += 1
                self.info["resample_alignment_samples"] += adjustment

        for incoming in self.blocks:
            if self.authorize: self.authorize()
            # A caller may supply an arbitrarily large bytes object; the parser
            # itself only sees bounded pieces and never accumulates that object.
            for position in range(0, len(incoming), 65536):
                block = incoming[position:position + 65536]
                self.info["raw_bytes"] += len(block)
                for packet in parser.feed(block):
                    if self.authorize: self.authorize()
                    self.info["complete_frames"] += 1
                    self.info["complete_bytes"] += len(packet)
                    rate = adts_sample_rate(packet)
                    if not rate:
                        self.info["unusable_header_frames"] += 1
                        self.info["unknown_loss"] = True
                        continue
                    duration = Fraction(1024 * ((packet[6] & 3) + 1), rate)
                    start = clock
                    clock += duration
                    try:
                        frames = ctx.decode(av.Packet(packet))
                        # AAC-LC is the observed source. Reject anomalous decoded
                        # durations rather than silently changing the source clock.
                        if not frames or sum((Fraction(f.samples, f.sample_rate) for f in frames), Fraction(0)) != duration:
                            raise ValueError("AAC packet duration differs from its framing")
                    except (av.error.FFmpegError, ValueError):
                        self.info["skipped_packets"] += 1
                        gaps = self.info["gaps"]
                        if gaps and gaps[-1]["end"] == round(float(start), 9):
                            gaps[-1]["end"] = round(float(clock), 9)
                        elif len(gaps) < 4096:
                            gaps.append({"start": round(float(start), 9), "end": round(float(clock), 9),
                                         "reason": "undecodable_packet"})
                        else:
                            self.info["gap_details_truncated"] = True
                        channels = ((packet[2] & 1) << 2) | (packet[3] >> 6)
                        layouts = {1: "mono", 2: "stereo", 3: "3.0", 4: "4.0", 5: "5.0", 6: "5.1", 7: "7.1"}
                        layout = layouts.get(channels, "mono")
                        # PyAV 19's planar 7.1 frame enumerates a ninth plane and raises.
                        # Packed float has one plane for all eight silent channels;
                        # preserve the header's rate/layout/duration and gap ledger.
                        silent_format = "flt" if channels == 7 else "fltp"
                        silent = av.AudioFrame(format=silent_format, layout=layout, samples=int(duration * rate))
                        silent.sample_rate = rate
                        for plane in silent.planes: plane.update(bytes(plane.buffer_size))
                        frames = [silent]
                    else:
                        self.info["decoded_frames"] += len(frames)
                        decoded_time += duration
                    frame_clock = start
                    for frame in frames:
                        frame.pts = None
                        shape = (frame.format.name, frame.layout.name, frame.sample_rate)
                        if resampler_shape is not None and shape != resampler_shape:
                            append(resampler.resample(None))
                            align(frame_clock)
                            resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
                        resampler_shape = shape
                        append(resampler.resample(frame))
                        frame_clock += Fraction(frame.samples, frame.sample_rate)
                    # Retain one sample until the next boundary can round/trim it;
                    # never retract data already yielded to playback or speech.
                    while len(pending) >= WINDOW_SAMPLES * 2 + 2:
                        data = bytes(pending[:WINDOW_SAMPLES * 2]); del pending[:WINDOW_SAMPLES * 2]
                        yield PCMWindow(emitted, data)
                        emitted += WINDOW_SAMPLES
        if resampler_shape is not None: append(resampler.resample(None))
        align(clock)
        while pending:
            data = bytes(pending[:WINDOW_SAMPLES * 2]); del pending[:WINDOW_SAMPLES * 2]
            yield PCMWindow(emitted, data)
            emitted += len(data) // 2
        self.info.update(resync_discarded_bytes=parser.resync_bytes,
                         partial_tail_bytes=self.info["raw_bytes"] - self.info["complete_bytes"] - parser.resync_bytes,
                         duration_seconds=round(float(clock), 9),
                         decoded_duration_seconds=round(float(decoded_time), 9),
                         undecodable_duration_seconds=round(float(clock - decoded_time), 9),
                         total_samples=emitted,
                         unknown_loss=bool(self.info["unknown_loss"] or parser.resync_bytes or
                                           self.info["raw_bytes"] - self.info["complete_bytes"] - parser.resync_bytes))
        if not self.info["decoded_frames"]:
            raise UndecodableAudio(self.info)


def decode_bytes(raw):
    """Compatibility helper; production processing consumes PCMStream windows."""
    import numpy as np
    stream = PCMStream((raw,))
    samples = [window.samples() for window in stream]
    return np.concatenate(samples) if samples else np.zeros(0, np.float32), stream.info


def transcribe_windows(speech, windows, authorize=None):
    """Use the same normalized samples/clock as seekable playback."""
    import numpy as np
    start = time.monotonic(); segments = []
    for window in windows:
        if authorize: authorize()
        pcm = window.samples()
        if not np.any(pcm):
            continue  # Never call a model on an entirely synthetic gap.
        options = {"authorize": authorize} if authorize and getattr(speech, "profile", None) is not None else {}
        segments.extend(speech.pcm(pcm, window.offset, **options))
    return segments, round(time.monotonic() - start, 3)


def cached_speech_model(model):
    """Resolve local weights only; normal startup must not refresh a Hub revision."""
    path = Path(model).expanduser()
    if not path.is_dir():
        from huggingface_hub import snapshot_download
        try:
            path = Path(snapshot_download(repo_id=model, local_files_only=True))
        except Exception:
            raise RuntimeError('Speech weights are unavailable locally; use inference prepare speech explicitly') from None
    if not (path / 'config.json').is_file() or not any((path / name).is_file() for name in ('weights.safetensors', 'weights.npz')):
        raise RuntimeError('The cached speech model is incomplete')
    return str(path.resolve())


class Speech:
    def __init__(self, model="mlx-community/whisper-base-mlx", language="en"):
        from beekit.transcribe import Transcriber
        self.transcriber = Transcriber(cached_speech_model(model), language)
        self.model = model

    def warm(self):
        self.transcriber.warm_up()

    def pcm(self, pcm, offset=0):
        return [asdict(s) for s in self.transcriber.transcribe(pcm, offset)]

    def windows(self, windows, authorize=None):
        return transcribe_windows(self, windows, authorize)

    def chunks(self, blocks, authorize=None):
        stream = PCMStream(blocks, authorize)
        segments, elapsed = self.windows(stream, authorize)
        return segments, elapsed, stream.info

    def file(self, path, authorize=None):
        return self.chunks(file_blocks(path), authorize)

    def bytes(self, raw, authorize=None):
        return self.chunks((raw,), authorize)
