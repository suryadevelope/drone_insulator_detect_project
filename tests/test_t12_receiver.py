"""Offline unit tests (no hardware): .venv\\Scripts\\python.exe -m unittest discover -s tests -v"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class TestRequestFraming(unittest.TestCase):
    def test_poll_request_exact_bytes(self):
        from t12_windows_ai.protocol.stream_initializer import build_poll_request
        # Android ReadThread idle poll: FF 02 00 55 00 A5
        self.assertEqual(build_poll_request(), bytes([0xFF, 0x02, 0x00, 0x55, 0x00, 0xA5]))

    def test_request_with_small_payload(self):
        from t12_windows_ai.protocol.stream_initializer import build_requests
        reqs = build_requests(b"HELLO", channel_type=0xA5)
        self.assertEqual(len(reqs), 1)
        # header len byte = chunk_len-1 = (1+5)-1 = 5, then type + data
        self.assertEqual(reqs[0], bytes([0xFF, 0x02, 0x00, 0x55, 0x05, 0xA5]) + b"HELLO")

    def test_chunking_250(self):
        from t12_windows_ai.protocol.stream_initializer import chunk_payload

        chunks = chunk_payload(b"x" * 600, channel_type=0xA5)
        self.assertEqual([len(c) for c in chunks], [251, 251, 101])
        self.assertTrue(all(c[0] == 0xA5 for c in chunks))


class TestPacketParser(unittest.TestCase):
    def test_single_frame(self):
        from t12_windows_ai.config import TYPE_VIDEO
        from t12_windows_ai.protocol.packet_parser import PacketParser, make_frame

        payload = b"\x00\x00\x00\x01\x67hello-h264"
        p = PacketParser()
        out = p.feed(make_frame(TYPE_VIDEO, payload))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].payload, payload)
        self.assertEqual(p.stats.video_packets, 1)

    def test_split_across_feeds(self):
        from t12_windows_ai.config import TYPE_VIDEO
        from t12_windows_ai.protocol.packet_parser import PacketParser, make_frame

        frame = make_frame(TYPE_VIDEO, b"ABC" * 100)
        p = PacketParser()
        self.assertEqual(p.feed(frame[:100]), [])
        self.assertEqual(p.feed(frame[100:511]), [])
        out = p.feed(frame[511:])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].payload, b"ABC" * 100)

    def test_multiple_packets_one_feed_and_garbage_resync(self):
        from t12_windows_ai.config import TYPE_GPS, TYPE_VIDEO
        from t12_windows_ai.protocol.packet_parser import PacketParser, make_frame

        p = PacketParser()
        blob = b"GARBAGE" + make_frame(TYPE_VIDEO, b"V") + make_frame(TYPE_GPS, b"G")
        out = p.feed(blob)
        self.assertEqual([pk.channel_type for pk in out], [TYPE_VIDEO, TYPE_GPS])
        self.assertGreaterEqual(p.stats.resync_dropped_bytes, len(b"GARBAGE"))

    def test_false_sync_inside_payload(self):
        from t12_windows_ai.config import TYPE_VIDEO
        from t12_windows_ai.protocol.packet_parser import PacketParser, make_frame

        # 0xFF bytes inside payload must not derail an aligned stream.
        payload = bytes([0xFF, 0xFF, 0xFF, 0x00, 0x42]) * 20
        p = PacketParser()
        out = p.feed(make_frame(TYPE_VIDEO, payload) + make_frame(TYPE_VIDEO, b"next"))
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0].payload, payload)
        self.assertEqual(out[1].payload, b"next")

    def test_bad_header_resync(self):
        from t12_windows_ai.config import TYPE_VIDEO
        from t12_windows_ai.protocol.packet_parser import PacketParser, make_frame

        p = PacketParser()
        fake = bytes([0xFF, 0xFF, 0xFF, 0x00]) + b"\x00" * 50  # paySize/type invalid
        out = p.feed(fake + make_frame(TYPE_VIDEO, b"ok"))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].payload, b"ok")
        self.assertGreaterEqual(p.stats.bad_headers, 1)

    def test_pay_size_clamped_and_parse_exact(self):
        from t12_windows_ai.config import PACKET_SIZE, TYPE_VIDEO
        from t12_windows_ai.protocol.packet_parser import parse_exact_frame

        frame = bytearray(PACKET_SIZE)
        frame[0] = 0xFF
        frame[1] = 0xFF  # paySize 65535 -> clamped to 508
        frame[2] = 0xFF
        frame[3] = TYPE_VIDEO
        frame[4:] = b"y" * (PACKET_SIZE - 4)
        pkt = parse_exact_frame(bytes(frame))
        self.assertIsNotNone(pkt)
        self.assertEqual(len(pkt.payload), 508)
        self.assertIsNone(parse_exact_frame(b"\x00" * 512))
        self.assertIsNone(parse_exact_frame(b"\xff short"))


class TestAnnexBReassembler(unittest.TestCase):
    def test_nal_split_like_android(self):
        from t12_windows_ai.protocol.stream_buffer import AnnexBReassembler

        r = AnnexBReassembler()
        sc = b"\x00\x00\x00\x01"
        self.assertEqual(r.feed(b"junk" + sc + b"SPS"), [])
        out = r.feed(b"-data" + sc + b"PPS-part")
        self.assertEqual(out, [sc + b"SPS-data"])
        tail = r.flush_tail()
        self.assertEqual(tail, sc + b"PPS-part")

    def test_start_code_split_across_packets(self):
        from t12_windows_ai.protocol.stream_buffer import AnnexBReassembler

        r = AnnexBReassembler()
        sc = b"\x00\x00\x00\x01"
        r.feed(sc + b"NAL1" + b"\x00\x00")
        out = r.feed(b"\x00\x01" + b"NAL2" + sc + b"NAL3")
        self.assertEqual(out, [sc + b"NAL1", sc + b"NAL2"])


class TestDeviceDetector(unittest.TestCase):
    def test_tid_filter(self):
        from t12_windows_ai.config import USB_PID, USB_VID
        from t12_windows_ai.usb.device_detector import DetectedPort, find_t12_ports

        ports = [
            DetectedPort("COM15", USB_VID, USB_PID, "0001", "CP210x", ""),
            DetectedPort("COM3", 0x0483, 0x5740, None, "STM", ""),
        ]
        found = find_t12_ports(ports)
        self.assertEqual([p.device for p in found], ["COM15"])


class TestH264DecoderSynthetic(unittest.TestCase):
    """Decoder validated against a real generated H.264 when ffmpeg/av present."""

    def test_decode_generated_h264_file(self):
        import subprocess
        import tempfile
        import shutil

        if shutil.which("ffmpeg") is None:
            self.skipTest("ffmpeg not on PATH")
        from t12_windows_ai.decoder.h264_decoder import H264Decoder
        from t12_windows_ai.protocol.stream_buffer import AnnexBReassembler

        with tempfile.TemporaryDirectory() as td:
            sample = Path(td) / "sample.h264"
            r = subprocess.run(
                ["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=15",
                 "-frames:v", "30", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                 "-g", "15", "-bsf:v", "h264_mp4toannexb", str(sample)],
                capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr[-500:])
            data = sample.read_bytes()
            self.assertGreater(len(data), 1000)

            dec = H264Decoder()
            reasm = AnnexBReassembler()
            frames = 0
            # packetise like the device: 508-byte payloads through the parser path
            for off in range(0, len(data), 508):
                for nal in reasm.feed(data[off:off + 508]):
                    frames += len(dec.decode(nal))
            for f in dec.flush():
                frames += 1
            self.assertGreaterEqual(frames, 20, f"only {frames} frames decoded")
            self.assertEqual((dec.stats.width, dec.stats.height), (320, 240))


if __name__ == "__main__":
    unittest.main()
