"""Skydroid T12 USB video receiver - Windows entry point.

Run with the project virtual environment ONLY:
    .venv\\Scripts\\python.exe main.py            # GUI (live T12 or replay)
    .venv\\Scripts\\python.exe main.py --diag     # list USB/COM devices
    .venv\\Scripts\\python.exe main.py --capture-raw recordings\\raw.h264 --seconds 15
    .venv\\Scripts\\python.exe main.py --replay recordings\\raw.h264
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Skydroid T12 USB1 video receiver (Windows)")
    parser.add_argument("--port", help="COM port, e.g. COM15 (auto-detect 10C4:EA60 if omitted)")
    parser.add_argument("--baud", type=int, default=4_000_000)
    parser.add_argument("--diag", action="store_true", help="print USB/COM enumeration and exit")
    parser.add_argument("--capture-raw", metavar="FILE.h264", help="headless: save raw Annex-B H.264 and exit")
    parser.add_argument("--seconds", type=float, default=15.0, help="capture duration for --capture-raw")
    parser.add_argument("--replay", metavar="FILE.h264", help="open GUI feeding a recorded .h264 through the decoder")
    args = parser.parse_args(argv)

    from t12_windows_ai.config import Settings

    settings = Settings(port=args.port, baud_rate=args.baud)

    if args.diag:
        from t12_windows_ai.usb.device_detector import describe_ports

        print(describe_ports())
        return 0

    if args.capture_raw:
        from tools.capture_raw import capture_raw

        return capture_raw(args.capture_raw, port=args.port, baud=args.baud, seconds=args.seconds)

    try:
        from PySide6.QtWidgets import QApplication
        from t12_windows_ai.dashboard.main_window import MainWindow
    except ImportError as exc:
        print(f"Missing GUI dependency ({exc}).Install INTO THE VENV ONLY:\n"
              "  .venv\\Scripts\\pip.exe install -r requirements.txt", file=sys.stderr)
        return 2

    app = QApplication(sys.argv[:1])
    window = MainWindow(settings)
    window.show()
    if args.replay:
        from PySide6.QtCore import QTimer

        QTimer.singleShot(300, lambda: _start_replay(window, args.replay))
    return app.exec()


def _start_replay(window, path: str) -> None:
    window.pipeline.start()
    from t12_windows_ai.video.video_pipeline import ReplaySource

    window.replay = ReplaySource(window.pipeline)
    window.replay.start_file(Path(path))
    window.btn_record.setEnabled(True)
    window.btn_snapshot.setEnabled(True)
    window.log(f"Replay: {path}")


if __name__ == "__main__":
    raise SystemExit(main())
