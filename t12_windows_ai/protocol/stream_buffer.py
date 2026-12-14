"""Annex-B reassembly mirror of FPVVideoClient.

Android concatenates every H.264 packet payload into a circular buffer, then
repeatedly extracts the slices between successive 00 00 00 01 start codes and
hands each slice (start code included) to the OpenH264 decoder. The tail after
the last start code is retained until the next start code arrives.

This class reproduces exactly that behaviour so the Windows decoder receives
the same byte stream (including SPS/PPS NALs) as the Android OpenH264 path.
"""
from ..config import ANNEXB_START_CODE


class AnnexBReassembler:
    def __init__(self) -> None:
        self._buf = bytearray()
        self.nals_emitted = 0

    def reset(self) -> None:
        self._buf.clear()
        self.nals_emitted = 0

    @property
    def buffered_bytes(self) -> int:
        return len(self._buf)

    def feed(self, payload: bytes) -> list[bytes]:
        """Append H.264 payload bytes; return every complete NAL unit
        (start code included) terminated by a following start code."""
        if payload:
            self._buf.extend(payload)
        out: list[bytes] = []
        sc = ANNEXB_START_CODE
        while True:
            first = self._buf.find(sc)
            if first < 0:
                break
            second = self._buf.find(sc, first + len(sc))
            if second < 0:
                break
            out.append(bytes(self._buf[first:second]))
            del self._buf[:second]
        # Drop everything before the first start code (pre-stream garbage),
        # but keep a possible partial start code at the very end.
        first = self._buf.find(sc)
        if first > 0:
            del self._buf[:first]
        elif first < 0 and len(self._buf) > len(sc):
            # Keep last 3 bytes: they may be a split start code.
            del self._buf[:-3]
        self.nals_emitted += len(out)
        return out

    def flush_tail(self) -> bytes:
        """Return (and clear) the retained tail - last, unterminated NAL."""
        tail = bytes(self._buf)
        self._buf.clear()
        return tail
