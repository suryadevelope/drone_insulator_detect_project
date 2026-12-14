"""End-to-end pipeline: USB packets -> Annex-B -> decoded BGR frames -> GUI/recorder.

Threading model (all buffers bounded):
  * receiver thread (usb/)  : poll loop, emits Packet objects
  * decoder thread (here)   : AnnexBReassembler + H264Decoder, emits BGR frames
  * GUI thread              : polls `latest_frame` (drop-oldest semantics,
                              exactly one frame retained) via take_latest_frame()

Also provides ReplaySource: wraps a recorded .h264 Annex-B file into wire
512-byte packets and feeds them through the *same* PacketParser path, so the
decoder/GUI can be validated offline with no hardware attached.
"""
import queue
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..config import MAX_PAYLOAD, Settings, TYPE_VIDEO
from ..decoder.h264_decoder import H264Decoder
from ..protocol.packet_parser import Packet, PacketParser, make_frame
from ..protocol.stream_buffer import AnnexBReassembler
from ..video.recorder import VideoRecorder


@dataclass
class PipelineStats:
    packets_in: int = 0
    video_packets: int = 0
    video_bytes: int = 0
    frames_decoded: int = 0
    width: int = 0
    height: int = 0
    decode_errors: int = 0
    fps_decoded: float = 0.0
    queue_drops: int = 0
    started_at: float = 0.0

    def snapshot(self) -> "PipelineStats":
        return PipelineStats(**{k: v for k, v in self.__dict__.items()})


class VideoPipeline:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or Settings()
        self.stats = PipelineStats()
        self.recorder = VideoRecorder()
        self._decoder = H264Decoder()
        self._reassembler = AnnexBReassembler()
        self._queue: queue.Queue[bytes] = queue.Queue(maxsize=self.settings.packet_queue_size)
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._latest_lock = threading.Lock()
        self._latest_frame: np.ndarray | None = None
        self._latest_ts: float = 0.0
        self._frame_times: list[float] = []
        self.on_frame = None      # optional callable[[ndarray], None] (recorder hook)
        self.on_packet = None     # optional callable[[Packet], None] (raw capture)
        self.on_error = None      # optional callable[[str], None]
        self.running = False

    # -- receiver callback (called from receiver thread) ---------------------
    def handle_packet(self, packet: Packet) -> None:
        self.stats.packets_in += 1
        if self.on_packet:
            try:
                self.on_packet(packet)
            except Exception:
                pass
        if not packet.is_video:
            return
        self.stats.video_packets += 1
        self.stats.video_bytes += len(packet.payload)
        try:
            self._queue.put_nowait(packet.payload)
        except queue.Full:
            # Drop-oldest: a stale mid-GOP chunk is worthless; resync happens
            # naturally at the next keyframe via the start-code splitter.
            try:
                self._queue.get_nowait()
            except queue.Empty:
                pass
            try:
                self._queue.put_nowait(packet.payload)
            except queue.Full:
                self.stats.queue_drops += 1

    # -- lifecycle ------------------------------------------------------------
    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self.running = True
        self.stats.started_at = time.monotonic()
        self._thread = threading.Thread(target=self._decode_loop, name="t12-decoder", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        self.running = False
        self.recorder.stop()
        for frame in self._decoder.flush():
            self._publish(frame)

    # -- decode loop ------------------------------------------------------------
    def _decode_loop(self) -> None:
        while not self._stop.is_set():
            try:
                payload = self._queue.get(timeout=0.05)
            except queue.Empty:
                continue
            for nal in self._reassembler.feed(payload):
                for frame in self._decoder.decode(nal):
                    self._publish(frame)
            self.stats.decode_errors = self._decoder.stats.decode_errors

    def _publish(self, frame: np.ndarray) -> None:
        self.stats.frames_decoded += 1
        self.stats.width = int(frame.shape[1])
        self.stats.height = int(frame.shape[0])
        now = time.monotonic()
        self._frame_times.append(now)
        if len(self._frame_times) > 120:
            del self._frame_times[:60]
        window = [t for t in self._frame_times if now - t <= 2.0]
        if len(window) >= 2:
            self.stats.fps_decoded = (len(window) - 1) / max(now - window[0], 1e-6)
        with self._latest_lock:
            self._latest_frame = frame
            self._latest_ts = now
        if self.recorder.is_recording:
            self.recorder.write(frame)
        if self.on_frame:
            try:
                self.on_frame(frame)
            except Exception:
                pass

    def take_latest_frame(self) -> tuple[np.ndarray | None, float]:
        with self._latest_lock:
            return self._latest_frame, self._latest_ts

    # -- recording ---------------------------------------------------------------
    def start_recording(self, path: str | Path, fps: float = 25.0) -> bool:
        frame, _ = self.take_latest_frame()
        if frame is None:
            return False
        return self.recorder.start(path, int(frame.shape[1]), int(frame.shape[0]), fps)

    def stop_recording(self) -> Path | None:
        return self.recorder.stop()

    def snapshot(self, directory: str | Path) -> Path | None:
        frame, _ = self.take_latest_frame()
        if frame is None:
            return None
        return VideoRecorder.snapshot(frame, directory)


class ReplaySource:
    """Feeds a recorded Annex-B .h264 file through the real packet parser,
    packetised exactly like the device (508-byte H.264 payloads, 512 frames),
    pacing optional. Used for offline decoder/GUI validation."""

    def __init__(self, pipeline: VideoPipeline, pace: bool = False):
        self.pipeline = pipeline
        self.pace = pace
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start_file(self, path: str | Path) -> None:
        data = Path(path).read_bytes()
        if not data:
            raise ValueError(f"Empty replay file: {path}")
        self.stop()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, args=(data,), daemon=True)
        self._thread.start()

    def _run(self, data: bytes) -> None:
        parser = PacketParser()
        for off in range(0, len(data), MAX_PAYLOAD):
            if self._stop.is_set():
                return
            frame_bytes = make_frame(TYPE_VIDEO, data[off:off + MAX_PAYLOAD])
            for packet in parser.feed(frame_bytes):
                self.pipeline.handle_packet(packet)
            if self.pace:
                time.sleep(0.002)

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
