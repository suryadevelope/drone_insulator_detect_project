"""512-byte response packet parser (UsbSerialConnection.ReadThread.readUartData).

Wire format of every response (device -> host), exactly 512 bytes:
    byte 0     : 0xFF sync
    byte 1..2  : paySize, big-endian uint16, clamped to 508 by the Android code
    byte 3     : channel type  0xA5 H.264 | 0xA3 data | 0xA7 GPS | 0xA1 debug
    byte 4..   : payload, paySize bytes (rest of the 512 is padding)

Android reads one 512-byte bulk transfer per poll and discards the packet if
the transfer is short. On Windows over the CP210x VCP driver, reads return
arbitrary chunk sizes, so this parser is a true stream parser: it tolerates
incomplete reads, multiple packets per read, garbage before a sync byte and
sync loss (resync by scanning for 0xFF followed by a plausible header).
"""
from dataclasses import dataclass, field

from ..config import HEADER_SIZE, KNOWN_TYPES, MAX_PAYLOAD, PACKET_SIZE, SYNC_BYTE, TYPE_VIDEO


@dataclass(frozen=True)
class Packet:
    channel_type: int
    payload: bytes

    @property
    def is_video(self) -> bool:
        return self.channel_type == TYPE_VIDEO


@dataclass
class ParserStats:
    packets: int = 0
    video_packets: int = 0
    other_packets: int = 0
    video_bytes: int = 0
    resync_dropped_bytes: int = 0
    bad_headers: int = 0


class PacketParser:
    """Incremental parser; feed() returns every complete packet now available."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self.stats = ParserStats()

    def reset(self) -> None:
        self._buf.clear()
        self.stats = ParserStats()

    @property
    def buffered_bytes(self) -> int:
        return len(self._buf)

    def feed(self, data: bytes) -> list[Packet]:
        if data:
            self._buf.extend(data)
        out: list[Packet] = []
        buf = self._buf
        while True:
            # Resync: skip everything before the next sync byte.
            idx = buf.find(SYNC_BYTE)
            if idx < 0:
                if buf:
                    self.stats.resync_dropped_bytes += len(buf)
                    buf.clear()
                break
            if idx > 0:
                self.stats.resync_dropped_bytes += idx
                del buf[:idx]
            if len(buf) < HEADER_SIZE:
                break
            pay_size = (buf[1] << 8) | buf[2]
            channel_type = buf[3]
            if pay_size > MAX_PAYLOAD or channel_type not in KNOWN_TYPES:
                # False sync (0xFF occurs inside H.264 payloads). Drop only
                # the sync byte and rescan - never guess a frame boundary.
                self.stats.bad_headers += 1
                self.stats.resync_dropped_bytes += 1
                del buf[0]
                continue
            if len(buf) < PACKET_SIZE:
                break  # incomplete packet: wait for more bytes
            payload = bytes(buf[HEADER_SIZE:HEADER_SIZE + pay_size])
            del buf[:PACKET_SIZE]
            self.stats.packets += 1
            if channel_type == TYPE_VIDEO:
                self.stats.video_packets += 1
                self.stats.video_bytes += len(payload)
            else:
                self.stats.other_packets += 1
            out.append(Packet(channel_type=channel_type, payload=payload))
        return out


def parse_exact_frame(frame: bytes) -> Packet | None:
    """Validate/decode one exactly-512-byte frame, mirroring the Android check
    `count == 512 && buffer[0] == 0xFF`, paySize clamped to 508."""
    if len(frame) != PACKET_SIZE or frame[0] != SYNC_BYTE:
        return None
    pay_size = min((frame[1] << 8) | frame[2], MAX_PAYLOAD)
    channel_type = frame[3]
    if channel_type not in KNOWN_TYPES:
        return None
    return Packet(channel_type=channel_type,
                  payload=bytes(frame[HEADER_SIZE:HEADER_SIZE + pay_size]))


def make_frame(channel_type: int, payload: bytes) -> bytes:
    """Build one 512-byte response frame (used by tests / replay source)."""
    payload = payload[:MAX_PAYLOAD]
    header = bytes((SYNC_BYTE, (len(payload) >> 8) & 0xFF, len(payload) & 0xFF, channel_type))
    return header + payload + bytes(PACKET_SIZE - HEADER_SIZE - len(payload))
