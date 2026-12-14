"""Headless raw capture: poll the T12 and dump the Annex-B H.264 stream.

Usage (venv only):
    .venv\\Scripts\\python.exe main.py --capture-raw recordings\\raw.h264 --seconds 15
    .venv\\Scripts\\python.exe -m tools.capture_raw recordings\\raw.h264 --seconds 15
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def capture_raw(out_path: str, port: str | None = None, baud: int = 4_000_000,
                seconds: float = 15.0) -> int:
    from t12_windows_ai.config import Settings
    from t12_windows_ai.decoder.h264_decoder import H264Decoder
    from t12_windows_ai.protocol.stream_buffer import AnnexBReassembler
    from t12_windows_ai.usb.device_detector import describe_ports, find_t12_ports, find_winusb_t12
    from t12_windows_ai.usb.serial_receiver import SerialReceiver
    from t12_windows_ai.usb.usb_receiver import UsbReceiver

    ports = find_t12_ports()
    use_winusb = (port == "winusb") or (port is None and not ports and find_winusb_t12())
    if port is None and not ports and not use_winusb:
        print("T12 not found (VID 10C4 / PID EA60):")
        print(describe_ports())
        print("Check: T12 powered on, USB1 data cable, another PC USB port.")
        return 3
    if not use_winusb:
        port = port or ports[0].device
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    reassembler = AnnexBReassembler()
    decoder = H264Decoder()
    written = 0
    frames = 0
    first_frame_at = None

    def on_packet(packet) -> None:
        nonlocal written, frames, first_frame_at
        if not packet.is_video:
            return
        for nal in reassembler.feed(packet.payload):
            with open(out, "ab") as fh:
                fh.write(nal)
            written += len(nal)
            got = decoder.decode(nal)
            if got:
                frames += len(got)
                if first_frame_at is None:
                    first_frame_at = time.monotonic()
                    print(f"[capture] first decoded frame {got[0].shape[1]}x{got[0].shape[0]}")

    settings = Settings(port=None if use_winusb else port, baud_rate=baud)
    receiver = UsbReceiver(settings) if use_winusb else SerialReceiver(settings)
    receiver.on_packet = on_packet
    receiver.on_error = lambda m: print(f"[capture] usb error: {m}", file=sys.stderr)
    transport_label = "WinUSB" if use_winusb else port
    print(f"[capture] opening {transport_label} @ {baud} baud 8N1 -> {out} for {seconds}s (poll FF 02 00 55 00 A5)")
    out.write_bytes(b"")  # truncate/create so size is meaningful even on failure
    if use_winusb:
        receiver.open()
    else:
        receiver.open(port=port, baud_rate=baud)
    receiver.start()
    try:
        t0 = time.monotonic()
        while time.monotonic() - t0 < seconds:
            time.sleep(0.5)
            ps = receiver.parser_stats
            print(f"[capture] t={time.monotonic()-t0:5.1f}s packets={ps.packets} "
                  f"video={ps.video_packets} ({ps.video_bytes/1024:.0f} KiB) "
                  f"polls={receiver.stats.polls_sent} timeouts={receiver.stats.poll_timeouts} "
                  f"resync_dropped={ps.resync_dropped_bytes} frames_decoded={frames}", flush=True)
    except KeyboardInterrupt:
        print("[capture] interrupted")
    finally:
        receiver.stop()

    size = out.stat().st_size if out.exists() else 0
    print(f"[capture] DONE file={out} bytes={size} frames_decoded={frames} "
          f"first_frame_at={first_frame_at}")
    if frames == 0:
        print("[capture] RESULT: NO frames decoded. See README 'Bring-up checklist' "
              "(power/cable/port/baud/latency-timer). Raw bytes, if any, are in the file.")
        return 4
    print(f"[capture] RESULT: OK - {frames} frames decoded from live T12 stream.")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Capture raw T12 H.264 headlessly")
    p.add_argument("out", help="output .h264 (Annex-B) file")
    p.add_argument("--port", help="COM port (auto-detect if omitted)")
    p.add_argument("--baud", type=int, default=4_000_000)
    p.add_argument("--seconds", type=float, default=15.0)
    a = p.parse_args(argv)
    return capture_raw(a.out, port=a.port, baud=a.baud, seconds=a.seconds)


if __name__ == "__main__":
    raise SystemExit(main())
