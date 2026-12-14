"""Windows USB device detection for the T12 (VID 0x10C4 / PID 0xEA60)."""
from dataclasses import dataclass

from ..config import USB_PID, USB_VID


@dataclass(frozen=True)
class DetectedPort:
    device: str            # COM name, e.g. "COM15"
    vid: int | None
    pid: int | None
    serial_number: str | None
    description: str
    hwid: str

    @property
    def is_t12(self) -> bool:
        return self.vid == USB_VID and self.pid == USB_PID


def list_serial_ports() -> list[DetectedPort]:
    import serial.tools.list_ports as list_ports

    ports: list[DetectedPort] = []
    for p in list_ports.comports():
        ports.append(DetectedPort(
            device=p.device,
            vid=p.vid,
            pid=p.pid,
            serial_number=p.serial_number,
            description=p.description or "",
            hwid=p.hwid or "",
        ))
    return ports


def find_t12_ports(ports: list[DetectedPort] | None = None) -> list[DetectedPort]:
    """All serial ports whose USB VID/PID match the T12 CP210x interface."""
    if ports is None:
        ports = list_serial_ports()
    return [p for p in ports if p.is_t12]


def find_winusb_t12() -> bool:
    """Return True if a T12 (10C4:EA60) is accessible via libusb/WinUSB."""
    try:
        import usb.core

        return usb.core.find(idVendor=USB_VID, idProduct=USB_PID) is not None
    except Exception:
        return False


def describe_ports(ports: list[DetectedPort] | None = None) -> str:
    if ports is None:
        ports = list_serial_ports()
    lines = []
    for p in ports:
        tag = "  <-- T12 (CP210x)" if p.is_t12 else ""
        vid = f"{p.vid:04X}" if p.vid is not None else "????"
        pid = f"{p.pid:04X}" if p.pid is not None else "????"
        lines.append(f"{p.device}: VID={vid} PID={pid} ({p.description}){tag}")
    if find_winusb_t12():
        lines.append(f"WinUSB: VID={USB_VID:04X} PID={USB_PID:04X} (CP210x via libusb/WinUSB)  <-- T12 (WinUSB)")
    if not lines:
        return "No COM/WinUSB ports found. T12 not detected: check USB1 cable (data, not charge-only), T12 powered on."
    return "\n".join(lines)
