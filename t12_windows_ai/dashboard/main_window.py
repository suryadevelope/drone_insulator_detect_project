"""Main window: connect/disconnect, live view, record/snapshot, status, event log."""
import time
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..ai.insulator_detector import DetectionWorker, InsulatorDetector, draw_detections
from ..config import Settings
from ..usb.device_detector import find_t12_ports, find_winusb_t12, list_serial_ports
from ..usb.serial_receiver import SerialReceiver
from ..usb.usb_receiver import UsbReceiver
from ..video.video_pipeline import ReplaySource, VideoPipeline
from .video_widget import VideoWidget

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class MainWindow(QMainWindow):
    def __init__(self, settings: Settings | None = None):
        super().__init__()
        self.settings = settings or Settings()
        self.setWindowTitle("Skydroid T12 — USB Video Receiver (Windows)")
        self.resize(1280, 800)

        self.pipeline = VideoPipeline(self.settings)
        self.detector = InsulatorDetector()
        self.detection_worker = DetectionWorker(self.detector)
        self._detect_enabled = False
        self.receiver: SerialReceiver | UsbReceiver | None = None
        self.replay: ReplaySource | None = None
        self._connected = False

        root = QWidget(self)
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)

        # --- toolbar row ----------------------------------------------------
        toolbar = QHBoxLayout()
        self.btn_connect = QPushButton("Connect T12")
        self.btn_connect.clicked.connect(self.toggle_connection)
        self.btn_replay = QPushButton("Replay .h264…")
        self.btn_replay.clicked.connect(self.load_replay)
        self.btn_record = QPushButton("● Record")
        self.btn_record.setEnabled(False)
        self.btn_record.clicked.connect(self.toggle_recording)
        self.btn_snapshot = QPushButton("Snapshot")
        self.btn_snapshot.setEnabled(False)
        self.btn_snapshot.clicked.connect(self.take_snapshot)
        self.btn_detect = QPushButton("AI Detect: OFF")
        self.btn_detect.setCheckable(True)
        self.btn_detect.setEnabled(False)
        self.btn_detect.clicked.connect(self.toggle_detection)
        for w in (self.btn_connect, self.btn_replay, self.btn_record, self.btn_snapshot, self.btn_detect):
            toolbar.addWidget(w)
        toolbar.addStretch(1)
        layout.addLayout(toolbar)

        # --- video ------------------------------------------------------------
        self.video = VideoWidget()
        layout.addWidget(self.video, stretch=3)

        # --- status row ---------------------------------------------------------
        status = QHBoxLayout()
        self.lbl_usb = QLabel("USB: disconnected")
        self.lbl_port = QLabel("Port: —")
        self.lbl_res = QLabel("Resolution: —")
        self.lbl_fps = QLabel("Decoded FPS: 0.0")
        self.lbl_packets = QLabel("Video packets: 0")
        self.lbl_decoder = QLabel("Decoder: idle")
        self.lbl_model = QLabel("AI model: not loaded (models/insulator_best.pt)")
        for w in (self.lbl_usb, self.lbl_port, self.lbl_res, self.lbl_fps,
                  self.lbl_packets, self.lbl_decoder, self.lbl_model):
            status.addWidget(w)
        layout.addLayout(status)

        # --- event log ------------------------------------------------------------
        self.log_list = QListWidget()
        self.log_list.setMaximumHeight(150)
        layout.addWidget(self.log_list, stretch=1)

        # --- timers -----------------------------------------------------------------
        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self._refresh_ui)
        self.refresh_timer.timeout.connect(self._refresh_status)
        self.refresh_timer.start(40)

        self.pipeline.on_error = lambda msg: self.log(f"Pipeline error: {msg}")
        self.log("Ready. Connect the T12 via USB1 (data cable) and power it on, then press Connect T12.")
        try:
            if self.detector.load():
                self._detect_enabled = True
                self.detection_worker.start()
                self.btn_detect.setEnabled(True)
                self.btn_detect.setChecked(True)
                self.btn_detect.setText("AI Detect: ON")
                self.lbl_model.setText(f"AI: {self.detector.active_model_name}")
                self.log(f"AI loaded: {self.detector.active_model_name} (YOLOv11).")
            else:
                self.log("AI: no model weights found — detection disabled.")
        except Exception as exc:
            self.log(f"AI load failed ({exc}) — detection disabled.")

    # ------------------------------------------------------------------ util
    def log(self, text: str) -> None:
        self.log_list.addItem(f"{time.strftime('%H:%M:%S')}  {text}")
        self.log_list.scrollToBottom()

    # ------------------------------------------------------------------ connect
    def toggle_connection(self) -> None:
        if self._connected:
            self._disconnect()
        else:
            self._connect()

    def _connect(self) -> None:
        ports = find_t12_ports()
        use_winusb = (self.settings.port == "winusb") or (
            self.settings.port is None and not ports and find_winusb_t12()
        )
        if not ports and not use_winusb and self.settings.port is None:
            all_ports = list_serial_ports()
            listing = "\n".join(
                f"  {p.device} VID={p.vid:04X} PID={p.pid:04X} ({p.description})"
                for p in all_ports if p.vid is not None
            ) or "  (no COM ports at all)"
            QMessageBox.warning(
                self, "T12 not found",
                "No CP210x device (VID 10C4 / PID EA60) detected.\n\n"
                "Seen ports:\n" + listing + "\n\n"
                "Check: T12 powered ON, USB1 *data* cable (not charge-only), "
                "try another PC USB port. Run: .venv\\Scripts\\python tools/diag_usb.py",
            )
            self.log("Connect failed: T12 CP210x (10C4:EA60) not present.")
            return
        port = "WinUSB" if use_winusb else (self.settings.port or ports[0].device)
        try:
            self.receiver = UsbReceiver(self.settings) if use_winusb else SerialReceiver(self.settings)
            self.receiver.on_packet = self.pipeline.handle_packet
            self.receiver.on_error = lambda m: self.log(f"USB error: {m}")
            if use_winusb:
                self.receiver.open()
            else:
                self.receiver.open(port=port)
        except Exception as exc:
            QMessageBox.critical(self, "Connect failed", f"{type(exc).__name__}: {exc}")
            self.log(f"Connect failed on {port}: {exc}")
            self.receiver = None
            return
        self.pipeline.start()
        self.receiver.start()
        self._connected = True
        self.btn_connect.setText("Disconnect")
        self.btn_record.setEnabled(True)
        self.btn_snapshot.setEnabled(True)
        self.lbl_port.setText(f"Port: {port} @ {self.receiver.settings.baud_rate}")
        self.log(f"Connected {port} @ {self.settings.baud_rate} baud 8N1. Polling started.")
        self.log("Waiting for H.264 packets (0xA5)…")

    def _disconnect(self) -> None:
        if self.receiver is not None:
            self.receiver.stop()
            self.receiver = None
        self.pipeline.stop()
        self._connected = False
        self.btn_connect.setText("Connect T12")
        self.btn_record.setEnabled(False)
        self.btn_snapshot.setEnabled(False)
        self.lbl_usb.setText("USB: disconnected")
        self.video.clear()
        self.log("Disconnected.")

    # ------------------------------------------------------------------ replay
    def load_replay(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Replay recorded H.264 (Annex-B)", str(PROJECT_ROOT), "H.264 (*.h264 *.264);;All files (*)"
        )
        if not path:
            return
        self.pipeline.start()
        self.replay = ReplaySource(self.pipeline)
        try:
            self.replay.start_file(path)
        except Exception as exc:
            QMessageBox.critical(self, "Replay failed", str(exc))
            return
        self.btn_record.setEnabled(True)
        self.btn_snapshot.setEnabled(True)
        self.log(f"Replay: {path} (packetised like the device, decoded by PyAV)")

    # ------------------------------------------------------------------ record/snapshot
    def toggle_recording(self) -> None:
        if self.pipeline.recorder.is_recording:
            path = self.pipeline.stop_recording()
            self.btn_record.setText("● Record")
            self.log(f"Recording stopped: {path}")
        else:
            rec_dir = PROJECT_ROOT / "recordings"
            path = rec_dir / time.strftime("t12_%Y%m%d_%H%M%S.mp4")
            if self.pipeline.start_recording(path):
                self.btn_record.setText("■ Stop")
                self.log(f"Recording: {path}")
            else:
                self.log("Cannot start recording: no decoded frame yet.")

    def take_snapshot(self) -> None:
        path = self.pipeline.snapshot(PROJECT_ROOT / "recordings")
        self.log(f"Snapshot saved: {path}" if path else "Snapshot failed: no frame yet.")

    def toggle_detection(self) -> None:
        self._detect_enabled = self.btn_detect.isChecked()
        self.btn_detect.setText("AI Detect: ON" if self._detect_enabled else "AI Detect: OFF")
        self.log(f"YOLOv11 detection {'enabled' if self._detect_enabled else 'paused'}.")

    # ------------------------------------------------------------------ UI refresh
    def _refresh_ui(self) -> None:
        if self.pipeline.running:
            frame, ts = self.pipeline.take_latest_frame()
            if frame is not None:
                if self._detect_enabled and self.detector.loaded:
                    self.detection_worker.submit(frame)
                    dets, _ = self.detection_worker.latest()
                    frame = draw_detections(frame, dets)
                self.video.show_frame(frame, ts)

    def _refresh_status(self) -> None:
        s = self.pipeline.stats
        if self._connected:
            self.lbl_usb.setText("USB: connected ✓" if self.receiver and self.receiver.is_open else "USB: error")
        self.lbl_res.setText(f"Resolution: {s.width}x{s.height}" if s.width else "Resolution: —")
        self.lbl_fps.setText(f"Decoded FPS: {s.fps_decoded:.1f}")
        self.lbl_packets.setText(f"Video packets: {s.video_packets} ({s.video_bytes/1024:.0f} KiB)")
        if s.frames_decoded:
            self.lbl_decoder.setText(f"Decoder: running, {s.frames_decoded} frames, {s.decode_errors} errors")
        if self.detector.loaded:
            if self._detect_enabled:
                dets, ms = self.detection_worker.latest()
                self.lbl_model.setText(f"AI: {self.detector.active_model_name} ({len(dets)} dets, {ms:.0f} ms)")
            else:
                self.lbl_model.setText(f"AI: {self.detector.active_model_name} (paused)")
        if self.receiver is not None:
            ps = self.receiver.parser_stats
            self.lbl_decoder.setToolTip(
                f"polls={self.receiver.stats.polls_sent} timeouts={self.receiver.stats.poll_timeouts} "
                f"packets={ps.packets} resync_dropped={ps.resync_dropped_bytes} "
                f"last_error={self.receiver.stats.last_error or '-'}"
            )

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        self.detection_worker.stop()
        if self.replay is not None:
            self.replay.stop()
        if self.receiver is not None:
            self.receiver.stop()
        self.pipeline.stop()
        super().closeEvent(event)
