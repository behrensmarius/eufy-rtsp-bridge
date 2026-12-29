"""Tests against a fake eufy-security-ws server. Run: python3 -m unittest discover tests"""
import base64
import hashlib
import json
import os
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FOLDER = os.path.join(ROOT, "custom_components", "eufy_rtsp_bridge")
sys.path.insert(0, FOLDER)
import bridge  # noqa: E402

SERIAL = "T0000TEST0000000"
DELTA = b"\x00\x00\x00\x01\x41delta"
KEY = b"\x00\x00\x00\x01\x67sps\x00\x00\x00\x01\x68pps\x00\x00\x00\x01\x65" + b"x" * 70000


class FakeServer:
    """Speaks just enough of the eufy-security-ws protocol."""

    def __init__(self, fail_starts=0, stop_after=None, silent=False):
        self.fail_starts, self.stop_after, self.silent = fail_starts, stop_after, silent
        self.commands = []
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(5)
        self.port = self.listener.getsockname()[1]
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            try:
                conn, _ = self.listener.accept()
            except OSError:
                return
            threading.Thread(target=self.serve, args=(conn,), daemon=True).start()

    @staticmethod
    def send(conn, obj):
        data = json.dumps(obj).encode()
        if len(data) < 126:
            head = struct.pack("!BB", 0x81, len(data))
        elif len(data) < 65536:
            head = struct.pack("!BBH", 0x81, 126, len(data))
        else:
            head = struct.pack("!BBQ", 0x81, 127, len(data))
        conn.sendall(head + data)

    @staticmethod
    def read(stream):
        first, second = stream.read(2)
        size = second & 127
        if size == 126:
            size = struct.unpack("!H", stream.read(2))[0]
        mask = stream.read(4)
        data = bytes(b ^ mask[i % 4] for i, b in enumerate(stream.read(size)))
        return None if first & 15 == 8 else json.loads(data)

    def video(self, conn, data, serial=SERIAL):
        self.send(conn, {"type": "event", "event": {
            "source": "device", "event": "livestream video data", "serialNumber": serial,
            "buffer": {"type": "Buffer", "data": list(data)}, "metadata": {"videoCodec": "H264"}}})

    def stream(self, conn):
        try:
            self.video(conn, b"other camera", "OTHER")
            self.video(conn, DELTA)
            count = 0
            while self.stop_after is None or count < self.stop_after:
                self.video(conn, KEY)
                count += 1
                time.sleep(0.05)
            self.send(conn, {"type": "event", "event": {
                "source": "device", "event": "livestream stopped", "serialNumber": SERIAL}})
        except OSError:
            pass

    def serve(self, conn):
        stream = conn.makefile("rb")
        key = ""
        while True:
            line = stream.readline().strip()
            if not line:
                break
            if line.lower().startswith(b"sec-websocket-key:"):
                key = line.split(b":", 1)[1].strip().decode()
        accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
        conn.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                     b"Connection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n")
        self.send(conn, {"type": "version", "maxSchemaVersion": 21})
        try:
            while True:
                message = self.read(stream)
                if message is None:
                    return
                self.commands.append(message["command"])
                result = {"type": "result", "success": True, "messageId": message["messageId"], "result": {}}
                start = message["command"] == "device.start_livestream"
                if start and self.fail_starts:
                    self.fail_starts -= 1
                    result.update(success=False, errorCode="device_livestream_failed")
                    start = False
                self.send(conn, result)
                if start and not self.silent:
                    threading.Thread(target=self.stream, args=(conn,), daemon=True).start()
        except (OSError, ValueError):
            self.commands.append("connection lost")


class BridgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def launch(self, server, *extra):
        self.addCleanup(server.listener.close)
        process = subprocess.Popen(
            [sys.executable, os.path.join(FOLDER, "bridge.py"), SERIAL, "--port", str(server.port), *extra],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=dict(os.environ, TMPDIR=self.tmp.name))
        self.addCleanup(process.stderr.close)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process

    def wait_for(self, server, command):
        deadline = time.time() + 5
        while command not in server.commands and time.time() < deadline:
            time.sleep(0.02)
        self.assertIn(command, server.commands)

    def test_starts_at_keyframe_and_stops_on_sigterm(self):
        server = FakeServer()
        process = self.launch(server)
        self.assertEqual(process.stdout.read(len(KEY) * 2), KEY * 2)
        process.send_signal(signal.SIGTERM)
        self.assertEqual(process.wait(5), 0)
        self.wait_for(server, "device.stop_livestream")

    def test_reader_leaving_releases_camera(self):
        server = FakeServer()
        process = self.launch(server)
        process.stdout.read(len(KEY))
        process.stdout.close()
        self.assertEqual(process.wait(5), 0)
        self.wait_for(server, "device.stop_livestream")

    def test_failed_start_is_retried(self):
        process = self.launch(FakeServer(fail_starts=1))
        self.assertEqual(process.stdout.read(len(KEY)), KEY)

    def test_camera_ending_the_stream_is_an_error(self):
        process = self.launch(FakeServer(stop_after=2))
        self.assertEqual(process.stdout.read(), KEY * 2)
        self.assertEqual(process.wait(5), 1)

    def test_silent_camera_times_out(self):
        process = self.launch(FakeServer(silent=True), "--start-timeout", "1", "--attempts", "1")
        self.assertEqual(process.wait(8), 1)

    def test_time_limit_blocks_until_viewer_has_left(self):
        server = FakeServer()
        process = self.launch(server, "--max-seconds", "1")
        process.stdout.read()
        self.assertEqual(process.wait(5), 3)
        self.assertEqual(self.launch(server, "--max-seconds", "1").wait(5), 3)
        self.assertEqual(server.commands.count("device.start_livestream"), 1)

    def test_guard_release(self):
        guard = bridge.Guard(SERIAL, 60, self.tmp.name)
        self.assertFalse(guard.blocked())
        guard.block()
        self.assertTrue(guard.blocked())
        os.utime(guard.path, (time.time() - 61,) * 2)
        self.assertFalse(guard.blocked())

    def test_parameter_sets(self):
        self.assertTrue(bridge.starts_with_parameter_set(KEY, "H264"))
        self.assertFalse(bridge.starts_with_parameter_set(DELTA, "H264"))
        self.assertTrue(bridge.starts_with_parameter_set(b"\x00\x00\x00\x01\x40\x01", "H265"))
        self.assertFalse(bridge.starts_with_parameter_set(b"\x00\x00\x00\x01\x02\x01", "H265"))


class VersionTest(unittest.TestCase):
    def test_manifest_and_script_have_the_same_version(self):
        with open(os.path.join(FOLDER, "manifest.json")) as file:
            self.assertEqual(json.load(file)["version"], bridge.__version__)


if __name__ == "__main__":
    unittest.main()
