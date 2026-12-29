#!/usr/bin/env python3
"""On-demand video source for go2rtc, fed by eufy-security-ws.

go2rtc starts this script when the first viewer connects and terminates it when
the last one leaves. The script asks eufy-security-ws for the camera's P2P
livestream and writes the raw H.264/H.265 (or AAC) data to stdout.

Only the Python standard library is used. Log output goes to stderr.
"""
import argparse
import base64
import json
import os
import re
import signal
import socket
import struct
import sys
import tempfile
import time

__version__ = "0.1.0"

SCHEMA_VERSION = 21
MAX_MESSAGE = 64 * 1024 * 1024


class BridgeError(Exception):
    """The livestream could not be started or ended unexpectedly."""


class Terminated(Exception):
    """go2rtc asked the script to stop."""


def log(text):
    print("eufy-rtsp-bridge: " + text, file=sys.stderr, flush=True)


class WebSocket:
    """Minimal WebSocket client (RFC 6455), text messages only."""

    def __init__(self, host, port, timeout=10):
        self.sock = socket.create_connection((host, port), timeout)
        self.buffer = b""
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((
            "GET / HTTP/1.1\r\nHost: {}:{}\r\nUpgrade: websocket\r\n"
            "Connection: Upgrade\r\nSec-WebSocket-Key: {}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n".format(host, port, key)).encode())
        while b"\r\n\r\n" not in self.buffer:
            self._fill()
        head, self.buffer = self.buffer.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise BridgeError("eufy-security-ws refused the WebSocket connection")
        self.message = b""

    def _fill(self):
        data = self.sock.recv(262144)
        if not data:
            raise BridgeError("eufy-security-ws closed the connection")
        self.buffer += data

    def _send_frame(self, opcode, payload):
        size = len(payload)
        if size < 126:
            head = struct.pack("!BB", 0x80 | opcode, 0x80 | size)
        elif size < 65536:
            head = struct.pack("!BBH", 0x80 | opcode, 0x80 | 126, size)
        else:
            head = struct.pack("!BBQ", 0x80 | opcode, 0x80 | 127, size)
        mask = os.urandom(4)
        body = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(head + mask + body)

    def send(self, obj):
        self._send_frame(1, json.dumps(obj).encode())

    def _parse_frame(self):
        """Return (fin, opcode, payload), or None while the frame is incomplete."""
        buf = self.buffer
        if len(buf) < 2:
            return None
        size, pos = buf[1] & 0x7F, 2
        if size == 126:
            if len(buf) < 4:
                return None
            size, pos = struct.unpack("!H", buf[2:4])[0], 4
        elif size == 127:
            if len(buf) < 10:
                return None
            size, pos = struct.unpack("!Q", buf[2:10])[0], 10
        if size > MAX_MESSAGE:
            raise BridgeError("message from eufy-security-ws is too large")
        if len(buf) < pos + size:
            return None
        self.buffer = buf[pos + size:]
        return buf[0] & 0x80, buf[0] & 0x0F, buf[pos:pos + size]

    def recv(self, timeout):
        """Return the next message, or None if none arrives within timeout."""
        deadline = time.monotonic() + timeout
        while True:
            frame = self._parse_frame()
            if frame is None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self.sock.settimeout(remaining)
                try:
                    self._fill()
                except socket.timeout:
                    return None
                finally:
                    self.sock.settimeout(10)
                continue
            fin, opcode, payload = frame
            if opcode == 8:
                raise BridgeError("eufy-security-ws closed the connection")
            if opcode == 9:
                self._send_frame(10, payload)
            elif opcode in (0, 1, 2):
                self.message += payload
                if fin:
                    message, self.message = self.message, b""
                    return json.loads(message)

    def close(self):
        try:
            self._send_frame(8, b"")
        except OSError:
            pass
        self.sock.close()


def starts_with_parameter_set(data, codec):
    """True if the chunk contains an SPS (H.264) or a VPS/SPS (H.265)."""
    for match in re.finditer(b"\x00\x00\x01", data):
        if match.end() >= len(data):
            break
        header = data[match.end()]
        if codec == "H265":
            if (header >> 1) & 0x3F in (32, 33):
                return True
        elif header & 0x1F == 7:
            return True
    return False


class Guard:
    """Keeps a forgotten viewer from draining the battery.

    After max_seconds the stream ends. go2rtc keeps retrying while somebody is
    still watching; every retry extends the block. It is lifted once there was
    no attempt for `release` seconds, i.e. after the viewer has left.
    """

    def __init__(self, serial, release, directory=None):
        name = "eufy-rtsp-bridge-{}.blocked".format(re.sub(r"\W", "_", serial))
        self.path = os.path.join(directory or tempfile.gettempdir(), name)
        self.release = release

    def block(self):
        with open(self.path, "w"):
            pass

    def blocked(self):
        try:
            age = time.time() - os.stat(self.path).st_mtime
        except FileNotFoundError:
            return False
        if age < self.release:
            self.block()
            return True
        try:
            os.unlink(self.path)
        except FileNotFoundError:
            pass
        return False


class Bridge:
    def __init__(self, args, output):
        self.args = args
        self.output = output
        self.ws = None
        self.started = False
        self.counter = 0
        self.sent = 0

    def request(self, command, **fields):
        self.counter += 1
        message_id = "{}-{}".format(command, self.counter)
        self.ws.send(dict(fields, messageId=message_id, command=command))
        return message_id

    def call(self, command, timeout=15, **fields):
        message_id = self.request(command, **fields)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            message = self.ws.recv(max(0.0, deadline - time.monotonic()))
            if message and message.get("type") == "result" and message.get("messageId") == message_id:
                return message
        raise BridgeError("no answer to " + command)

    def connect(self):
        self.ws = WebSocket(self.args.host, self.args.port)
        version = self.ws.recv(10) or {}
        if version.get("type") != "version":
            raise BridgeError("this is not an eufy-security-ws server")
        schema = min(SCHEMA_VERSION, version.get("maxSchemaVersion", SCHEMA_VERSION))
        if not self.call("set_api_schema", schemaVersion=schema).get("success"):
            raise BridgeError("eufy-security-ws rejected schema {}".format(schema))
        if not self.call("start_listening").get("success"):
            raise BridgeError("eufy-security-ws rejected start_listening")

    def start(self):
        result = self.call("device.start_livestream", serialNumber=self.args.serial)
        code = result.get("errorCode")
        if not result.get("success") and code != "device_livestream_already_running":
            raise BridgeError("livestream not started: {}".format(code))
        self.started = True

    def stop(self):
        """Release the livestream. eufy-security-ws ends it with the last client."""
        if self.ws is None:
            return
        if self.started:
            self.started = False
            try:
                self.request("device.stop_livestream", serialNumber=self.args.serial)
            except OSError:
                pass
        self.ws.close()
        self.ws = None

    def forward(self):
        wanted = "livestream audio data" if self.args.audio else "livestream video data"
        begin = time.monotonic()
        last = begin
        synced = self.args.audio
        while True:
            now = time.monotonic()
            if self.args.max_seconds and now - begin > self.args.max_seconds:
                return
            limit = self.args.stall_timeout if self.sent else self.args.start_timeout
            if now - last > limit:
                raise BridgeError("no data from the camera for {} s".format(limit))
            message = self.ws.recv(1)
            if not message or message.get("type") != "event":
                continue
            event = message.get("event", {})
            if event.get("serialNumber") != self.args.serial:
                continue
            if event.get("event") == "livestream stopped":
                self.started = False
                raise BridgeError("the camera ended the livestream")
            if event.get("event") != wanted:
                continue
            data = bytes(event["buffer"]["data"])
            last = time.monotonic()
            if not synced:
                codec = event.get("metadata", {}).get("videoCodec", "H264")
                if not starts_with_parameter_set(data, codec):
                    continue
                synced = True
            if not self.sent:
                log("first data after {:.1f} s".format(last - begin))
            self.output.write(data)
            self.output.flush()
            self.sent += len(data)

    def run(self):
        for attempt in range(1, self.args.attempts + 1):
            try:
                self.connect()
                self.start()
                self.forward()
                return
            except (BridgeError, socket.timeout, ConnectionError) as error:
                if isinstance(error, BrokenPipeError):
                    raise
                if self.sent or attempt == self.args.attempts:
                    raise
                log("attempt {} failed: {}".format(attempt, error))
            finally:
                self.stop()
            time.sleep(1)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Eufy P2P livestream as a go2rtc exec source.")
    parser.add_argument("serial", help="serial number of the camera")
    parser.add_argument("--host", default="127.0.0.1", help="eufy-security-ws host (default: %(default)s)")
    parser.add_argument("--port", type=int, default=3000, help="eufy-security-ws port (default: %(default)s)")
    parser.add_argument("--audio", action="store_true", help="write the audio track instead of the video")
    parser.add_argument("--max-seconds", type=int, default=300,
                        help="end the stream after this time to save battery, 0 = never (default: %(default)s)")
    parser.add_argument("--release-seconds", type=int, default=90,
                        help="pause without viewers before a new stream may start after that (default: %(default)s)")
    parser.add_argument("--start-timeout", type=int, default=20, help="seconds to wait for the first data")
    parser.add_argument("--stall-timeout", type=int, default=15, help="seconds without data before giving up")
    parser.add_argument("--attempts", type=int, default=2, help="start attempts (default: %(default)s)")
    parser.add_argument("--version", action="version", version=__version__)
    return parser.parse_args(argv)


def on_signal(signum, frame):
    # Only the first signal interrupts, so that cleaning up can finish.
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    raise Terminated()


def main(argv=None):
    args = parse_args(argv)
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    guard = Guard(args.serial + ("-audio" if args.audio else ""), args.release_seconds)
    if args.max_seconds and guard.blocked():
        log("time limit reached earlier, waiting until nobody is watching")
        return 3
    bridge = Bridge(args, sys.stdout.buffer)
    try:
        bridge.run()
    except (Terminated, BrokenPipeError):
        # Nobody is reading any more; keep Python from flushing into a closed pipe.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    except (BridgeError, OSError) as error:
        log("stopped: {}".format(error))
        return 1
    guard.block()
    log("time limit of {} s reached".format(args.max_seconds))
    return 3


if __name__ == "__main__":
    sys.exit(main())
