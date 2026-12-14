"""Direct WinUSB/libusb transport - fallback if no COM port is exposed.

Implements Cp2102SerialDriver exactly:
  open(): claim every interface, use the LAST interface's bulk endpoints,
          control transfers (request type 65):
            0x00 IFC_ENABLE = 1, 0x07 SET_MHS = 771, 0x01 SET_BAUDDIV = 384
  setParameters(4000000, 8, 1, 0):
            0x1E SET_BAUDRATE (4-byte little-endian baud),
            0x03 SET_LINE_CTL = 0x800 (8 data bits), then 0 (parity), 0 (1 stop)
  close(): 0x00 IFC_ENABLE = 0

IMPORTANT: using this backend requires the device's Windows driver to be
replaced by WinUSB (e.g. with Zadig), which removes the CP210x COM port.
This application never does that automatically - use the serial backend
unless the T12 genuinely exposes no COM port on Windows.
"""
import queue
import threading
import time

from ..config import (
    BAUD_RATE,
    PACKET_SIZE,
    READ_TIMEOUT_MS,
    SECOND_READ_TIMEOUT_MS,
    USB_PID,
    USB_VID,
    Settings,
)
from ..protocol.packet_parser import PacketParser, ParserStats
from ..protocol.stream_initializer import build_poll_request, build_requests
from .serial_receiver import ReceiverStats

_REQTYPE_HOST_TO_DEVICE = 65  # 0x41, as in Cp2102SerialDriver.setConfigSingle()


class UsbReceiver:
    """Polling CP210x receiver over raw USB bulk endpoints (pyusb)."""

    def __init__(self, settings: Settings | None = None, baud_rate: int | None = None):
        self.settings = settings or Settings()
        self.baud_rate = baud_rate or self.settings.baud_rate
        self._dev = None
        self._ep_in = None
        self._ep_out = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.on_packet = None
        self.on_error = None
        self.stats = ReceiverStats()
        self.parser = PacketParser()
        self._outbound: queue.Queue[bytes] = queue.Queue(maxsize=64)
        self.running = False

    @property
    def is_open(self) -> bool:
        return self._dev is not None

    @property
    def parser_stats(self) -> ParserStats:
        return self.parser.stats

    # -- lifecycle ---------------------------------------------------------
    def open(self) -> None:
        import usb.core
        import usb.util

        dev = usb.core.find(idVendor=USB_VID, idProduct=USB_PID)
        if dev is None:
            raise RuntimeError(f"USB device {USB_VID:04X}:{USB_PID:04X} not found via libusb")
        self._dev = dev
        try:
            cfg = dev.get_active_configuration()
        except usb.core.USBError:
            dev.set_configuration()
            cfg = dev.get_active_configuration()
        # Claim all interfaces (Android claims each interface in open()).
        ifaces = list(cfg)
        for iface in ifaces:
            try:
                usb.util.claim_interface(dev, iface.bInterfaceNumber)
            except Exception:
                pass
        data_iface = ifaces[-1]
        for ep in data_iface:
            if usb.util.endpoint_direction(ep.bEndpointAddress) == usb.util.ENDPOINT_IN:
                self._ep_in = ep
            else:
                self._ep_out = ep
        if self._ep_in is None or self._ep_out is None:
            raise RuntimeError("CP210x bulk IN/OUT endpoints not found")
        self._config(0x00, 1)      # IFC_ENABLE
        self._config(0x07, 771)    # SET_MHS (RTS+DTR asserted pattern)
        try:
            self._config(0x01, 384)    # SET_BAUDDIV (CP2102 only; CP2102N stalls and uses 0x1E)
        except Exception:
            pass
        self._set_parameters()

    def _config(self, request: int, value: int) -> None:
        self._dev.ctrl_transfer(_REQTYPE_HOST_TO_DEVICE, request, value, 0, None, 5000)

    def _set_parameters(self) -> None:
        baud = self.baud_rate
        data = bytes((baud & 0xFF, (baud >> 8) & 0xFF, (baud >> 16) & 0xFF, (baud >> 24) & 0xFF))
        self._dev.ctrl_transfer(_REQTYPE_HOST_TO_DEVICE, 0x1E, 0, 0, data, 5000)  # SET_BAUDRATE
        self._config(0x03, 0x800)  # SET_LINE_CTL: 8 data bits, no parity, 1 stop bit

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self.running = True
        self._thread = threading.Thread(target=self._run, name="t12-usb-rx", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        self.running = False
        if self._dev is not None:
            try:
                self._config(0x00, 0)  # IFC_DISABLE, as Cp2102SerialDriver.close()
            except Exception:
                pass
            import usb.util
            usb.util.dispose_resources(self._dev)
            self._dev = None

    def queue_payload(self, payload: bytes, channel_type: int = 0xA5) -> None:
        for req in build_requests(payload, channel_type):
            try:
                self._outbound.put_nowait(req)
            except queue.Full:
                self.stats.queue_drops += 1

    # -- main loop ----------------------------------------------------------
    def _run(self) -> None:
        import usb.core

        while not self._stop.is_set():
            try:
                self._poll_once()
            except usb.core.USBTimeoutError:
                pass
            except Exception as exc:
                self.stats.errors += 1
                self.stats.last_error = f"{type(exc).__name__}: {exc}"
                if self.on_error:
                    self.on_error(self.stats.last_error)
                time.sleep(0.05)

    def _poll_once(self) -> None:
        try:
            request = self._outbound.get_nowait()
        except queue.Empty:
            request = build_poll_request()
        self._ep_out.write(request, timeout=1000)
        self.stats.polls_sent += 1
        self.stats.bytes_written += len(request)

        deadline = time.monotonic() + (READ_TIMEOUT_MS + SECOND_READ_TIMEOUT_MS) / 1000.0
        got_packet = False
        while time.monotonic() < deadline and not self._stop.is_set():
            remaining_ms = max(1, int((deadline - time.monotonic()) * 1000))
            try:
                chunk = bytes(self._ep_in.read(PACKET_SIZE, timeout=remaining_ms))
            except Exception:
                chunk = b""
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
        return self._dev is not None
