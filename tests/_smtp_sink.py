"""A tiny SMTP server on localhost for tests (Python 3.12 has no ``smtpd``): plain text, no TLS,
``AUTH PLAIN`` accepted (or refused with ``refuse_auth``), messages kept in ``messages``."""

from __future__ import annotations

import base64
import socketserver
import threading
from email import message_from_bytes
from email.policy import default as default_policy
from typing import Any, Dict, List


class SmtpSink:
    def __init__(self, refuse_auth: bool = False) -> None:
        self.messages: List[Dict[str, Any]] = []
        self.logins: List[str] = []
        self.refuse_auth = refuse_auth
        self._lock = threading.Lock()
        sink = self

        class Handler(socketserver.StreamRequestHandler):
            def reply(self, line: str) -> None:
                self.wfile.write((line + "\r\n").encode())

            def handle(self) -> None:
                self.reply("220 sink ready")
                mail_from, rcpts = "", []
                while True:
                    raw = self.rfile.readline()
                    if not raw:
                        return
                    line = raw.decode("utf-8", "replace").rstrip("\r\n")
                    cmd = line.split(" ", 1)[0].upper()
                    if cmd == "EHLO":
                        self.reply("250-sink")
                        self.reply("250-AUTH PLAIN")
                        self.reply("250 8BITMIME")
                    elif cmd == "HELO":
                        self.reply("250 sink")
                    elif cmd == "AUTH":
                        parts = line.split()
                        if sink.refuse_auth:
                            self.reply("535 5.7.8 bad credentials for secret-echo")
                            continue
                        user = base64.b64decode(parts[2]).split(b"\0")[1].decode() if len(parts) > 2 else ""
                        with sink._lock:
                            sink.logins.append(user)
                        self.reply("235 ok")
                    elif cmd == "MAIL":
                        mail_from, rcpts = line.split(":", 1)[1].strip().strip("<>").split(">")[0], []
                        self.reply("250 ok")
                    elif cmd == "RCPT":
                        rcpts.append(line.split(":", 1)[1].strip().strip("<>").split(">")[0])
                        self.reply("250 ok")
                    elif cmd == "DATA":
                        self.reply("354 go")
                        buf = []
                        while True:
                            d = self.rfile.readline()
                            if d in (b".\r\n", b".\n", b""):
                                break
                            buf.append(d[1:] if d.startswith(b"..") else d)
                        msg = message_from_bytes(b"".join(buf), policy=default_policy)
                        with sink._lock:
                            sink.messages.append({"from": mail_from, "to": list(rcpts), "subject": str(msg["Subject"]),
                                                  "body": msg.get_body(("plain",)).get_content(), "msg": msg})
                        self.reply("250 queued")
                    elif cmd in ("RSET", "NOOP"):
                        self.reply("250 ok")
                    elif cmd == "QUIT":
                        self.reply("221 bye")
                        return
                    else:
                        self.reply("502 not implemented")

        class Server(socketserver.ThreadingTCPServer):
            daemon_threads = True
            allow_reuse_address = True

        self.server = Server(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def env(self, **extra: str) -> Dict[str, str]:
        out = {"FATHOM_SMTP_HOST": "127.0.0.1", "FATHOM_SMTP_PORT": str(self.port), "FATHOM_SMTP_TLS": "none",
               "FATHOM_SMTP_FROM": "fathom@example.org", "FATHOM_NOTIFY_SCHEDULER": "0"}
        out.update(extra)
        return out

    def __enter__(self) -> "SmtpSink":
        self.thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.server.shutdown()
        self.server.server_close()
