"""H.264 decoding via PyAV/FFmpeg (Windows replacement for Android OpenH264)."""
from dataclasses import dataclass

import numpy as np


@dataclass
class DecoderStats:
    nals_fed: int = 0
    bytes_fed: int = 0
    frames_decoded: int = 0
    decode_errors: int = 0
    width: int = 0
    height: int = 0
    last_error: str = ""


class H264Decoder:
    """Feeds Annex-B NAL units (as produced by AnnexBReassembler) into an
    FFmpeg h264 decoder context and returns BGR24 frames for OpenCV.

    The Android OpenH264 wrapper was fed one start-code-delimited slice at a
    time; FFmpeg's parser accepts the same slices (each begins with
    00 00 00 01), so no behaviour change is needed.
    """

    def __init__(self) -> None:
        import av

        self._av = av
        self._codec = av.CodecContext.create("h264", "r")
        try:
            self._codec.thread_count = 0
        except Exception:
            pass
        self.stats = DecoderStats()

    def decode(self, nal: bytes) -> list[np.ndarray]:
        """Decode one Annex-B slice; returns 0..n BGR frames."""
        if not nal:
            return []
        self.stats.nals_fed += 1
        self.stats.bytes_fed += len(nal)
        try:
            frames = self._codec.decode(self._av.Packet(nal))
        except Exception as exc:
            self.stats.decode_errors += 1
            self.stats.last_error = f"{type(exc).__name__}: {exc}"
            return []
        out: list[np.ndarray] = []
        for frame in frames:
            try:
                img = frame.to_ndarray(format="bgr24")
            except Exception as exc:
                self.stats.decode_errors += 1
                self.stats.last_error = f"{type(exc).__name__}: {exc}"
                continue
            if img.size == 0:
                continue
            self.stats.frames_decoded += 1
            self.stats.width = int(img.shape[1])
            self.stats.height = int(img.shape[0])
            out.append(img)
        return out

    def feed_stream(self, data: bytes) -> list[np.ndarray]:
        """Decode arbitrary Annex-B bytes (used by replay/offline mode)."""
        return self.decode(data)

    def flush(self) -> list[np.ndarray]:
        try:
            frames = self._codec.decode()
        except Exception:
            return []
        return [f.to_ndarray(format="bgr24") for f in frames if f.to_ndarray(format="bgr24").size]

    def reset(self) -> None:
        import av
        self._codec = av.CodecContext.create("h264", "r")
        self.stats = DecoderStats()
