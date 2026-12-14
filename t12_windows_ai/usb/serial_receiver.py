"""Serial (CP210x VCP) transport - the primary Windows path.

Faithful port of UsbSerialConnection.ReadThread.readUartData():

  loop:
    write poll request (or next queued outbound chunk request)
    read with 20 ms timeout; if a full 512-byte packet did not arrive,
    wait out the remainder and try one more 40 ms read (Android behaviour)
    dispatch packet by channel type (0xA5 -> H.264 callback)

Differences forced by Windows/PySerial, all supersets of the Android logic:
  * ser.read() returns arbitrary chunk sizes (CP210x VCP), so bytes go
    through the stream PacketParser instead of assuming one bulk transfer
    == one packet. Incomplete/multiple packets per read are handled there.
  * the per-poll deadline is 20 ms + 40 ms of *accumulation*, matching the
    two Android reads; on expiry nothing is discarded from the parser
    buffer - the stream resynchronises itself on the next valid header.
"""
import queue
import threading
import time
from dataclasses import dataclass

from ..config import (
    PACKET_SIZE,
    READ_TIMEOUT_MS,
    SECOND_READ_TIMEOUT_MS,
    TYPE_VIDEO,
    WRITE_TIMEOUT_MS,
    Settings,
)
from ..protocol.packet_parser import Packet, PacketParser, ParserStats
from ..protocol.stream_initializer import build_poll_request, build_requests


@dataclass
class ReceiverStats:
    polls_sent: int = 0
    poll_timeouts: int = 0
    bytes_read: int = 0
    bytes_written: int = 0
    queue_drops: int = 0
    errors: int = 0
    last_error: str = ""


class SerialReceiver:
    """Polling CP210x receiver. Callback signature: fn(Packet)."""

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or Settings()
        self._ser = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.on_packet = None  # callable[[Packet], None]
        self.on_error = None   # callable[[str], None]
        self.stats = ReceiverStats()
        self.parser = PacketParser()
        self._outbound: queue.Queue[bytes] = queue.Queue(maxsize=64)
        self.running = False

    # -- lifecycle ---------------------------------------------------------
    def open(self, port: str | None = None, baud_rate: int | None = None) -> None:
        import serial

        port = port or self.settings.port
        if not port:
            raise ValueError("No COM port given and no T12 CP210x port was auto-detected")
        baud = baud_rate or self.settings.baud_rate
        # 4,000,000 baud 8N1 exactly as UsbSerialConnection.openConnection().
        self._ser = serial.Serial(
            port=port,
            baudrate=baud,
            bytesize=serial.EIGHTBITS,
            stopbits=serial.STOPBITS_ONE,
            parity=serial.PARITY_NONE,
            timeout=0.005,
            write_timeout=WRITE_TIMEOUT_MS / 1000.0,
            xonxoff=False,
            rtscts=False,
            dsrdtr=False,
        )
        self._ser.reset_input_buffer()
        self._ser.reset_output_buffer()

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self.running = True
        self._thread = threading.Thread(target=self._run, name="t12-serial-rx", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        self.running = False
        if self._ser is not None:
            try:
                self._ser.close()
            except Exception:
                pass
            self._ser = None

    # -- outbound (only ever used for queued payload chunks, never guessed) -
    def queue_payload(self, payload: bytes, channel_type: int = TYPE_VIDEO) -> None:
        for req in build_requests(payload, channel_type):
            try:
                self._outbound.put_nowait(req)
            except queue.Full:
                self.stats.queue_drops += 1

    # -- main loop ----------------------------------------------------------
    def _run(self) -> None:
        ser = self._ser
        while not self._stop.is_set():
            try:
                self._poll_once(ser)
            except Exception as exc:  # serial unplugged etc.
                self.stats.errors += 1
                self.stats.last_error = f"{type(exc).__name__}: {exc}"
                if self.on_error:
                    self.on_error(self.stats.last_error)
                time.sleep(0.05)

    def _poll_once(self, ser) -> None:
        try:
            request = self._outbound.get_nowait()
        except queue.Empty:
            request = build_poll_request()
        ser.write(request)
        self.stats.polls_sent += 1
        self.stats.bytes_written += len(request)

        deadline = time.monotonic() + (READ_TIMEOUT_MS + SECOND_READ_TIMEOUT_MS) / 1000.0
        got_packet = False
        while time.monotonic() < deadline and not self._stop.is_set():
            chunk = ser.read(PACKET_SIZE)
            if chunk:
                self.stats.bytes_read += len(chunk)
                for packet in self.parser.feed(chunk):
                    got_packet = True
                    if self.on_packet:
                        self.on_packet(packet)
            if got_packet:
                break
        if not got_packet:
            self.stats.poll_timeouts += 1

    @property
    def parser_stats(self) -> ParserStats:
        return self.parser.stats

    @property
    def is_open(self) -> bool:
        return self._ser is not None and self._ser.is_open
