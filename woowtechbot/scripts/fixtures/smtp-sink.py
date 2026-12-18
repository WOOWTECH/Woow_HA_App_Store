#!/usr/bin/env python3
"""Local-only SMTP sink for isolated integration tests.

This server never forwards mail. It accepts one configured recipient, optionally
requires synthetic AUTH credentials after STARTTLS, and atomically stores only
accepted messages in a private output directory. It deliberately logs no SMTP
commands, addresses, credentials, headers, or message bodies.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import os
import re
import signal
import socket
import socketserver
import ssl
import tempfile
import threading
import uuid
from pathlib import Path


LOOPBACK = "127.0.0.1"
DEFAULT_PORT = 2525
MAX_LINE = 1000
MAX_MESSAGE = 10 * 1024 * 1024
AUTH_USER_ENV = "SMTP_SINK_AUTH_USERNAME"
AUTH_PASSWORD_ENV = "SMTP_SINK_AUTH_PASSWORD"
_EMAIL = re.compile(r"\A[^\s<>@,;:]+@[^\s<>@,;:]+\Z")


class ProtocolError(Exception):
    """A peer sent an invalid or oversized SMTP line."""


def _recipient(value: str) -> str:
    if not isinstance(value, str) or not _EMAIL.fullmatch(value):
        raise ValueError("allowed recipient must be one plain email address")
    return value


def _private_output_dir(path: str) -> Path:
    output = Path(path)
    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = output.lstat()
    if not output.is_dir() or output.is_symlink():
        raise ValueError("output directory must be a real directory")
    if info.st_uid != os.getuid():
        raise ValueError("output directory must be owned by the current user")
    os.chmod(output, 0o700)
    return output


def _auth_credentials() -> tuple[bytes, bytes] | None:
    username = os.environ.get(AUTH_USER_ENV)
    password = os.environ.get(AUTH_PASSWORD_ENV)
    if (username is None) != (password is None):
        raise ValueError("set both optional SMTP sink AUTH environment variables or neither")
    if username is None:
        return None
    if not username or not password or any(c in username + password for c in "\r\n\x00"):
        raise ValueError("optional SMTP sink AUTH credentials must be non-empty single-line values")
    return username.encode("utf-8"), password.encode("utf-8")


def _decode_b64(value: bytes) -> bytes | None:
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        return None


class SmtpSinkHandler(socketserver.BaseRequestHandler):
    server: "SmtpSinkServer"

    def setup(self) -> None:
        self.sock: socket.socket = self.request
        self.sock.settimeout(30)
        self.pending = bytearray()
        self.secure = False
        self.authenticated = False
        self.mail_from: bytes | None = None
        self.recipients: list[str] = []
        self.seen_ehlo = False

    def _send(self, response: bytes) -> None:
        self.sock.sendall(response + b"\r\n")

    def _line(self) -> bytes | None:
        while b"\n" not in self.pending:
            chunk = self.sock.recv(4096)
            if not chunk:
                return None
            self.pending.extend(chunk)
            if len(self.pending) > MAX_LINE and b"\n" not in self.pending:
                raise ProtocolError
        end = self.pending.index(b"\n") + 1
        raw = bytes(self.pending[:end])
        del self.pending[:end]
        if len(raw) > MAX_LINE:
            raise ProtocolError
        return raw.rstrip(b"\r\n")

    def _reset(self) -> None:
        self.mail_from = None
        self.recipients = []

    def _ehlo(self) -> None:
        capabilities = [b"250-smtp-sink", b"250-SIZE " + str(MAX_MESSAGE).encode("ascii")]
        if not self.secure:
            capabilities.append(b"250 STARTTLS")
        elif self.server.auth_credentials is not None:
            capabilities.append(b"250-AUTH PLAIN LOGIN")
            capabilities[-1] = b"250 AUTH PLAIN LOGIN"
        else:
            capabilities[-1] = b"250 OK"
        for response in capabilities:
            self._send(response)

    def _starttls(self) -> bool:
        if self.secure or not self.seen_ehlo or self.mail_from or self.recipients:
            self._send(b"503 Bad sequence of commands")
            return True
        if self.pending:
            self._send(b"554 Pipelining across STARTTLS is not supported")
            return False
        self._send(b"220 Ready to start TLS")
        try:
            self.sock = self.server.tls_context.wrap_socket(self.sock, server_side=True)
            self.sock.settimeout(30)
        except (OSError, ssl.SSLError):
            return False
        self.pending.clear()
        self.secure = True
        self.authenticated = False
        self.seen_ehlo = False
        self._reset()
        return True

    def _auth_plain(self, initial: bytes | None) -> bool:
        if initial is None:
            self._send(b"334 ")
            initial = self._line()
            if initial is None:
                return False
        elif initial == b"=":
            initial = b""
        decoded = _decode_b64(initial)
        parts = decoded.split(b"\x00") if decoded is not None else []
        credentials = self.server.auth_credentials
        if (credentials is not None and len(parts) == 3
                and parts[1] == credentials[0] and parts[2] == credentials[1]):
            self.authenticated = True
            self._send(b"235 2.7.0 Authentication successful")
        else:
            self._send(b"535 5.7.8 Authentication credentials invalid")
        return True

    def _auth_login(self, initial: bytes | None) -> bool:
        if initial is None:
            self._send(b"334 VXNlcm5hbWU6")
            username = self._line()
        else:
            username = initial
        if username is None:
            return False
        self._send(b"334 UGFzc3dvcmQ6")
        password = self._line()
        credentials = self.server.auth_credentials
        if (password is None or credentials is None
                or _decode_b64(username) != credentials[0]
                or _decode_b64(password) != credentials[1]):
            self._send(b"535 5.7.8 Authentication credentials invalid")
        else:
            self.authenticated = True
            self._send(b"235 2.7.0 Authentication successful")
        return password is not None

    def _auth(self, argument: bytes) -> bool:
        if not self.secure:
            self._send(b"538 5.7.11 Encryption required for requested authentication mechanism")
            return True
        if self.server.auth_credentials is None:
            self._send(b"502 5.5.1 Authentication not configured")
            return True
        mechanism, separator, initial = argument.partition(b" ")
        mechanism = mechanism.upper()
        response = initial if separator else None
        if mechanism == b"PLAIN":
            return self._auth_plain(response)
        if mechanism == b"LOGIN":
            return self._auth_login(response)
        self._send(b"504 5.5.4 Unsupported authentication mechanism")
        return True

    def _write_message(self, message: bytes) -> None:
        temporary: str | None = None
        try:
            fd, temporary = tempfile.mkstemp(prefix=".smtp-sink-", suffix=".tmp",
                                             dir=self.server.output_dir)
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(message)
                stream.flush()
                os.fsync(stream.fileno())
            destination = self.server.output_dir / ("message-" + uuid.uuid4().hex + ".eml")
            os.replace(temporary, destination)
            temporary = None
            dir_fd = os.open(self.server.output_dir, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        finally:
            if temporary is not None:
                try:
                    os.unlink(temporary)
                except FileNotFoundError:
                    pass

    def _data(self) -> bool:
        self._send(b"354 End data with <CR><LF>.<CR><LF>")
        message = bytearray()
        oversized = False
        while True:
            line = self._line()
            if line is None:
                return False
            if line == b".":
                break
            if line.startswith(b".."):
                line = line[1:]
            if not oversized:
                message.extend(line + b"\r\n")
                if len(message) > MAX_MESSAGE:
                    message.clear()
                    oversized = True
        if oversized:
            self._send(b"552 5.3.4 Message size exceeds fixed maximum message size")
            self._reset()
            return True
        try:
            self._write_message(bytes(message))
        except OSError:
            self._send(b"451 4.3.0 Local message storage failed")
            self._reset()
            return True
        self._send(b"250 2.0.0 Message accepted for local test capture")
        self._reset()
        return True

    def _command(self, line: bytes) -> bool:
        command, _, argument = line.partition(b" ")
        command = command.upper()
        argument = argument.strip()

        if command in (b"EHLO", b"HELO"):
            self.seen_ehlo = True
            if command == b"HELO":
                self._send(b"250 smtp-sink")
            else:
                self._ehlo()
            return True
        if command == b"NOOP":
            self._send(b"250 OK")
            return True
        if command == b"QUIT":
            self._send(b"221 2.0.0 Bye")
            return False
        if command == b"RSET":
            self._reset()
            self._send(b"250 2.0.0 Reset state")
            return True
        if command == b"STARTTLS":
            return self._starttls()
        if command == b"AUTH":
            return self._auth(argument)
        if command == b"MAIL":
            if self.server.auth_credentials is not None and not self.authenticated:
                self._send(b"530 5.7.0 Authentication required")
            elif not self.seen_ehlo or not argument.upper().startswith(b"FROM:"):
                self._send(b"503 5.5.1 Bad sequence or syntax")
            else:
                self.mail_from = argument[5:]
                self.recipients = []
                self._send(b"250 2.1.0 Sender accepted")
            return True
        if command == b"RCPT":
            if self.mail_from is None or not argument.upper().startswith(b"TO:"):
                self._send(b"503 5.5.1 Bad sequence or syntax")
                return True
            path = argument[3:].split(None, 1)[0]
            if len(path) < 3 or path[:1] != b"<" or path[-1:] != b">":
                self._send(b"501 5.1.3 Bad recipient address syntax")
                return True
            try:
                recipient = path[1:-1].decode("ascii")
            except UnicodeDecodeError:
                self._send(b"501 5.1.3 Bad recipient address syntax")
                return True
            if recipient != self.server.allowed_recipient:
                self._send(b"550 5.1.1 Recipient not allowed by local test sink")
            elif self.recipients:
                self._send(b"452 4.5.3 Only one recipient is allowed")
            else:
                self.recipients.append(self.server.allowed_recipient)
                self._send(b"250 2.1.5 Recipient accepted")
            return True
        if command == b"DATA":
            if self.mail_from is None or self.recipients != [self.server.allowed_recipient]:
                self._send(b"503 5.5.1 Need one accepted recipient first")
            else:
                return self._data()
            return True
        self._send(b"502 5.5.1 Command not implemented")
        return True

    def handle(self) -> None:
        self._send(b"220 smtp-sink ESMTP ready")
        try:
            while True:
                line = self._line()
                if line is None or not self._command(line):
                    return
        except (OSError, ssl.SSLError, ProtocolError, UnicodeError):
            return
        finally:
            try:
                self.sock.close()
            except OSError:
                pass


class SmtpSinkServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = False
    block_on_close = True

    def __init__(self, port: int, tls_context: ssl.SSLContext, output_dir: Path,
                 allowed_recipient: str, auth_credentials: tuple[bytes, bytes] | None):
        self.tls_context = tls_context
        self.output_dir = output_dir
        self.allowed_recipient = allowed_recipient
        self.auth_credentials = auth_credentials
        super().__init__((LOOPBACK, port), SmtpSinkHandler, bind_and_activate=True)


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cert", required=True, help="synthetic TLS certificate PEM")
    parser.add_argument("--key", required=True, help="synthetic TLS private key PEM")
    parser.add_argument("--output-dir", required=True, help="private directory for accepted .eml files")
    parser.add_argument("--allowed-recipient", required=True, type=_recipient,
                        help="the sole recipient permitted by this sink")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    return parser.parse_args()


def main() -> int:
    args = _arguments()
    if not 1 <= args.port <= 65535:
        raise SystemExit("port must be between 1 and 65535")
    output_dir = _private_output_dir(args.output_dir)
    credentials = _auth_credentials()
    tls_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls_context.minimum_version = ssl.TLSVersion.TLSv1_2
    tls_context.load_cert_chain(args.cert, args.key)

    stop = threading.Event()
    server = SmtpSinkServer(args.port, tls_context, output_dir, args.allowed_recipient, credentials)

    def request_stop(_signum: int, _frame: object) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    server.timeout = 0.5
    print(f"smtp-sink listening on {LOOPBACK}:{args.port}", flush=True)
    try:
        while not stop.is_set():
            server.handle_request()
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
