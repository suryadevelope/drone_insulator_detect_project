"""USB/COM enumeration diagnostics (venv only):
    .venv\\Scripts\\python.exe -m tools.diag_usb
Prints PySerial ports, highlights VID 10C4 / PID EA60, and (Windows only,
no extra deps) shells out to PowerShell PnP enumeration as a cross-check.
"""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main() -> int:
    from t12_windows_ai.usb.device_detector import describe_ports, find_t12_ports

    print("=== PySerial COM ports ===")
    print(describe_ports())
    t12 = find_t12_ports()
    print(f"\nT12 candidates (10C4:EA60): {[p.device for p in t12] or 'NONE - device not enumerated'}")
    if sys.platform.startswith("win"):
        print("\n=== PowerShell PnP (VID_10C4, any status incl. ghost) ===")
        ps = ("Get-PnpDevice | Where-Object { $_.InstanceId -match 'VID_10C4' } | "
              "Select-Object Status,Class,FriendlyName,InstanceId | Format-List | Out-String")
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                               capture_output=True, text=True, timeout=60)
            print(r.stdout.strip() or "(no VID_10C4 device ever enumerated on this PC)")
            if r.stderr.strip():
                print("stderr:", r.stderr.strip()[:500])
        except Exception as exc:
            print(f"PnP query failed: {exc}")
    print("\nIf NONE: T12 powered off, USB1 charge-only cable, or wrong port. "
          "This PC previously enumerated it as 'Silicon Labs CP210x USB to UART Bridge (COM15)', "
          "so the CP210x VCP driver is already installed.")
    return 0 if t12 else 3


if __name__ == "__main__":
    raise SystemExit(main())
