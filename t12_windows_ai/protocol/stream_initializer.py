"""Outbound poll/request framing (UsbSerialConnection.ReadThread + putPayload).

There is NO separate stream-initialisation command: opening the CP210x port at
4,000,000 baud 8N1 and then continuously polling is what starts the video.
Each loop iteration the Android code writes exactly one request, then reads
exactly one 512-byte response packet:

  * no outbound payload queued  -> 6-byte poll:  FF 02 00 55 00 A5
  * outbound payload queued     -> 5-byte header + chunk, header byte4 = len-1:
        FF 02 00 55 <chunk_len-1> <type> <chunk data...>
    where <type> is 0xA5 (video/AT), 0xA3 (data), 0xA7 (GPS) or 0xA1 (debug)
    (UsbSerialControl.sendVideo/sendCMDData/sendGPS/sendDebug).

This module only builds the poll and the generic chunked-request framing.
AT command strings (camera settings etc.) are intentionally not generated
here, and no flight/gimbal/PTZ commands exist in this application.
"""
from ..config import (
    OUTBOUND_MAX_DATA_PER_CHUNK,
    PACKET_SIZE,
    REQUEST_MARKER,
    SYNC_BYTE,
    TYPE_VIDEO,
)


def _request_header(request_len: int) -> bytes:
    return bytes((
        SYNC_BYTE,
        (PACKET_SIZE >> 8) & 0xFF,
        PACKET_SIZE & 0xFF,
        REQUEST_MARKER,
        request_len & 0xFF,
    ))


def build_poll_request() -> bytes:
    """The idle poll written every loop iteration when nothing is queued.

    Android: req = [FF, 02, 00, 55, 00]; buff = req + [A5]  ->  FF 02 00 55 00 A5
    """
    return _request_header(0) + bytes((TYPE_VIDEO,))


def chunk_payload(payload: bytes, channel_type: int = TYPE_VIDEO) -> list[bytes]:
    """Split an outbound payload the way putPayload() does: <=250 data bytes
    per chunk, each chunk prefixed with the 1-byte channel type."""
    if not payload:
        return [bytes((channel_type,))]
    chunks: list[bytes] = []
    for off in range(0, len(payload), OUTBOUND_MAX_DATA_PER_CHUNK):
        chunks.append(bytes((channel_type,)) + payload[off:off + OUTBOUND_MAX_DATA_PER_CHUNK])
    return chunks


def build_request_with_payload(chunk: bytes) -> bytes:
    """req[4] = chunk.length - 1 (Android), followed by the chunk itself."""
    return _request_header(len(chunk) - 1) + chunk


def build_requests(payload: bytes, channel_type: int = TYPE_VIDEO) -> list[bytes]:
    """Full request byte-strings for every chunk of `payload`."""
    return [build_request_with_payload(c) for c in chunk_payload(payload, channel_type)]
