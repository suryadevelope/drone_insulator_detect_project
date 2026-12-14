# Skydroid T12 USB Video Receiver — Windows (native Python)

Direct USB1 video receiver for the Skydroid T12, ported from `fpvlibrary-v1.4.aar`
(decompiled with CFR and verified class-by-class). No Android phone, no screen
mirroring, no cloud. Decode is PyAV/FFmpeg (the Android `.so` OpenH264 builds
cannot load on Windows). Inspection/ML is a later phase — see “ML later” below.

## ⚠ Current hardware status on this PC (checked 2026-12-14)

| Check | Result |
|---|---|
| PnP present devices | **No `VID_10C4&PID_EA60` device present** |
| PnP history (incl. ghosts) | `Silicon Labs CP210x USB to UART Bridge (COM15)` — Status *Unknown* (ghost = disconnected) |
| PySerial ports | Only `COM7` STMicroelectronics Virtual COM (unrelated device) |
| CP210x VCP driver | **Already installed** (it created COM15 previously — no driver work needed) |

So the T12 is not currently enumerating: powered off, charge-only cable, wrong
USB port/socket, or USB1 not active. **Live footage has therefore NOT yet been
seen on Windows** — everything below is proven offline (unit tests + replay),
and the exact bring-up steps are at the end. Do not treat replay as live video.

## Protocol (verified in the AAR, not guessed)

Device identity: `USB VID_10C4 / PID_EA60` (Silicon Labs CP2102, `Cp2102SerialDriver`,
`BusinessUtils.deviceIsUartVideoDevice`, `device_filter.xml` = 4292/60000).
Transport on Windows: CP210x Virtual COM port via PySerial at **4,000,000 baud 8N1**
(`UsbSerialConnection.openConnection`: `setParameters(4000000, 8, 1, 0)`).
A raw WinUSB/libusb backend (`usb/usb_receiver.py`) also implements the CP210x
vendor control transfers exactly, but using it requires replacing the VCP driver
with WinUSB — not done automatically; only needed if no COM port ever appears.

It is a **request/response poll protocol** — there is no stream-init command:

* Idle poll (host → device), every loop iteration: `FF 02 00 55 00 A5`
  (`req=[FF, packSize_hi, packSize_lo, 0x55, 0]`, then `0xA5`).
* With an outbound payload chunk: `FF 02 00 55 <len-1> <type> <data…>`,
  chunked to ≤250 data bytes (`putPayload`). This app only ever sends the
  idle poll; no AT/PTZ/flight commands are generated anywhere.
* Response (device → host), **exactly 512 bytes** per poll: `[0]=0xFF`,
  `[1..2]=paySize big-endian` (clamped to 508), `[3]=type`, `[4..]=payload`.
  Types: `0xA5` H.264, `0xA3` data, `0xA7` GPS, `0xA1` debug.
* H.264 payloads concatenated = Annex-B stream (`00 00 00 01 …`), split at
  start codes and decoded slice-by-slice — exactly `FPVVideoClient`.
  Rendered frames were I420 on Android; PyAV yields BGR24 for OpenCV here.

Timing mirrored from Android: 20 ms first read, +40 ms continuation read.
On Windows reads return arbitrary chunks, so `PacketParser` is a stream
parser with resync (see `protocol/packet_parser.py`).

## Layout

```
main.py                     GUI entry (--diag / --capture-raw / --replay)
t12_windows_ai/
  config.py                 VID/PID, baud, packet constants (cited sources)
  usb/device_detector.py    COM enumeration, T12 filter
  usb/serial_receiver.py    CP210x VCP poll loop (primary transport)
  usb/usb_receiver.py       raw libusb transport (fallback, needs WinUSB)
  protocol/stream_initializer.py  poll/request builders
  protocol/packet_parser.py       512-byte stream parser + resync
  protocol/stream_buffer.py       Annex-B NAL reassembler (FPVVideoClient twin)
  decoder/h264_decoder.py         PyAV h264 -> BGR frames
  video/video_pipeline.py         threads: packets -> decode -> latest frame
  video/recorder.py               MP4 + JPEG snapshot
  dashboard/main_window.py        PySide6 GUI
  ai/insulator_detector.py        ML interface stub (no weights -> no detections)
tools/diag_usb.py           USB/COM diagnostics
tools/capture_raw.py        headless raw .h264 capture + live decode check
tests/test_t12_receiver.py  offline unit tests (13)
recordings/                 sample.h264 (synthetic), snapshots, captures
```

## Install — virtualenv ONLY

Everything runs from the project `.venv`; nothing is installed globally.

```powershell
python -m venv .venv                              # already created on this PC
.venv\Scripts\pip.exe install -r requirements.txt # pyserial, opencv, av, PySide6, pyusb
.venv\Scripts\pip.exe freeze > requirements-lock.txt
```

## Run

```powershell
run.bat                                            # GUI (uses .venv)
.venv\Scripts\python.exe main.py --diag            # enumerate USB/COM
.venv\Scripts\python.exe main.py --capture-raw recordings\raw.h264 --seconds 15
.venv\Scripts\python.exe main.py                   # GUI: Connect T12 / Replay .h264…
```

GUI: Connect/Disconnect, Disconnect-safe replay, Record (MP4), Snapshot (JPG),
status bar (USB, port, resolution, decoded FPS, packet count, decoder state),
event log. All processing is local; empty AI placeholder labelled as such.

## Tests actually executed (this PC, .venv)

```
.venv\Scripts\python.exe -m unittest discover -s tests -v   -> 13 tests OK
  request framing (exact poll bytes FF 02 00 55 00 A5), 250-byte chunking
  parser: split reads, multi-packet reads, garbage/bad-header resync,
          0xFF-in-payload, paySize clamp, exact-frame validation
  Annex-B: NAL split, start-code split across packets
  device filter 10C4:EA60; decoder on ffmpeg-generated 320x240 H.264
Replay end-to-end (recordings/sample.h264, synthetic 640x480 testsrc):
  66 video packets / 33,346 B -> 74 frames decoded, 640x480 BGR, snapshot JPG OK
  GUI offscreen smoke: window + video widget rendered replay frames
    (recordings/gui_smoke.png, recordings/snap_*.jpg — non-blank, verified numerically)
Recorder unit check: 30/30 frames round-tripped through MP4 (320x240)
Live capture probe:  FAILED to start — T12 not enumerated (exit 3, see top)
```

## Bring-up checklist (to get real footage)

1. Power the T12 **on**; use the **USB1** port with a **data** cable (charge-only
   cables enumerate nothing); try a rear/direct PC USB port, not a hub.
2. `.venv\Scripts\python.exe main.py --diag` — expect
   `Silicon Labs CP210x USB to UART Bridge (COMxx)` with `VID=10C4 PID=EA60`
   (COM number may differ from the old COM15). No driver install needed on
   this PC; on a clean PC install Silicon Labs CP210x VCP driver.
3. `.venv\Scripts\python.exe main.py --capture-raw recordings\raw.h264 --seconds 15`
   — expect rising `video=` packet counts and `frames_decoded > 0`.
   - Packets but 0 frames → keep the `.h264`, check with
     `ffprobe`/`ffmpeg -i recordings\raw.h264`; Annex-B issues are
     diagnosable offline via `--replay`.
   - Timeouts climbing / very low FPS → CP210x **Latency Timer**: Device
     Manager → Ports → CP210x → Advanced → set 1 ms (default 16 ms can
     throttle poll round-trips on Windows; Android bulk has no such timer).
   - Port opens but zero/garbled packets → verify baud acceptance at
     4,000,000 (the AAR value). Diagnostic only: `--baud 3000000` /
     `--baud 921600` in capture tool to see whether the Windows VCP driver
     rejected 4M, then report back — the wire poll bytes never change.
4. Then `.venv\Scripts\python.exe main.py` → **Connect T12** for the live GUI.

## Deliberately not yet implemented (later phase)

Insulator detection/tracking/agents (YOLO26/RF-DETR, ByteTrack, LangGraph/Ollama):
`ai/insulator_detector.py` defines the contract and loads
`models/insulator_best.pt` if present; with no custom weights it returns no
detections rather than inventing results from generic pretrained weights.
No PTZ/flight/LED/camera-setting commands exist in this codebase.
Damaged-insulator output, when added, is preliminary visual inspection
requiring qualified-engineer review — never an automated maintenance decision.
