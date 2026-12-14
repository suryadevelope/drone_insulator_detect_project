"""Constants verified against fpvlibrary-v1.4.aar (decompiled with CFR 0.152).

Sources:
  - device_filter.xml            : vendor-id 4292 (0x10C4), product-id 60000 (0xEA60)
  - BusinessUtils.deviceIsUartVideoDevice : VID 4292 / PID 60000
  - Cp2102SerialDriver.getSupportedDevices: {4292: [60000]}  -> Silicon Labs CP210x
  - UsbSerialConnection.openConnection    : baudRate = 4000000, setParameters(baud, 8, 1, 0)
  - UsbSerialConnection.ReadThread        : packSize 512, poll framing (see protocol/)
"""
from dataclasses import dataclass

USB_VID = 0x10C4
USB_PID = 0xEA60

BAUD_RATE = 4_000_000          # UsbSerialConnection.openConnection()
DATA_BITS = 8
STOP_BITS = 1
PARITY = "N"

PACKET_SIZE = 512              # ReadThread.readUartData(): int packSize = 512
HEADER_SIZE = 4                # sync(1) + paySize(2 BE) + type(1)
MAX_PAYLOAD = PACKET_SIZE - HEADER_SIZE  # 508

TYPE_VIDEO = 0xA5              # -91 signed: H.264 payloads, and AT video commands to device
TYPE_DATA = 0xA3               # -93 signed: data (telemetry) payloads
TYPE_GPS = 0xA7                # -89 signed: GPS payloads
TYPE_DEBUG = 0xA1              # -95 signed: debug / remote payloads
KNOWN_TYPES = frozenset((TYPE_VIDEO, TYPE_DATA, TYPE_GPS, TYPE_DEBUG))

SYNC_BYTE = 0xFF               # -1 signed
REQUEST_MARKER = 0x55          # req[3] = 85 in ReadThread

READ_TIMEOUT_MS = 20           # first bulk read timeout (Android)
SECOND_READ_TIMEOUT_MS = 40    # continuation read timeout (Android)
WRITE_TIMEOUT_MS = 1000

# Outbound payload chunking (UsbSerialConnection.putPayload): max 250 data bytes
# per chunk, preceded by the 1-byte channel type.
OUTBOUND_MAX_DATA_PER_CHUNK = 250

ANNEXB_START_CODE = b"\x00\x00\x00\x01"  # FPVVideoClient.H264Header


@dataclass(frozen=True)
class Settings:
    port: str | None = None
    baud_rate: int = BAUD_RATE
    read_timeout_ms: int = READ_TIMEOUT_MS
    second_read_timeout_ms: int = SECOND_READ_TIMEOUT_MS
    packet_queue_size: int = 512
    frame_queue_size: int = 8
