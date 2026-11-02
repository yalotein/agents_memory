#!/usr/bin/env python3
"""Exercise RAGFlow's Email Canvas component against an isolated STARTTLS sink.

Install the locked RAGFlow test environment, then install aiosmtpd==1.4.6 in that
environment before running this script. The sink binds only to loopback and never
relays messages to an external mail server.
"""

from __future__ import annotations

import json
import os
import socket
import ssl
import subprocess
import tempfile
from email import message_from_bytes
from email.header import decode_header, make_header
from pathlib import Path

from agent.canvas import Canvas
from agent.tools.email import Email, EmailParam
from aiosmtpd.controller import Controller
from aiosmtpd.smtp import AuthResult

TEST_USER = "acceptance-sender@example.test"
TEST_PASSWORD = "local-sink-only-password"


class CaptureHandler:
    def __init__(self) -> None:
        self.messages: list[dict[str, object]] = []

    async def handle_DATA(self, server, session, envelope):
        self.messages.append(
            {
                "mail_from": envelope.mail_from,
                "rcpt_tos": list(envelope.rcpt_tos),
                "content": envelope.content,
            }
        )
        return "250 Message accepted for isolated test"


def main() -> None:
    handler = CaptureHandler()
    auth_mechanisms: list[str] = []

    def authenticate(server, session, envelope, mechanism, auth_data):
        auth_mechanisms.append(mechanism)
        accepted = (
            auth_data.login == TEST_USER.encode() and auth_data.password == TEST_PASSWORD.encode()
        )
        return AuthResult(success=accepted, handled=False)

    with tempfile.TemporaryDirectory(prefix="am-email-smtp-qa-") as temp_dir:
        cert = Path(temp_dir) / "localhost.crt"
        key = Path(temp_dir) / "localhost.key"
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "1",
                "-keyout",
                str(key),
                "-out",
                str(cert),
                "-subj",
                "/CN=localhost",
                "-addext",
                "subjectAltName=DNS:localhost,IP:127.0.0.1",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        os.environ["SSL_CERT_FILE"] = str(cert)
        tls_context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        tls_context.load_cert_chain(str(cert), str(key))

        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]

        controller = Controller(
            handler,
            hostname="127.0.0.1",
            port=port,
            tls_context=tls_context,
            auth_required=True,
            auth_require_tls=True,
            authenticator=authenticate,
        )
        controller.start()
        try:
            canvas = Canvas(
                json.dumps(
                    {
                        "components": {},
                        "history": [],
                        "path": [],
                        "retrieval": {"chunks": [], "doc_aggs": []},
                    }
                ),
                task_id="email-smtp-acceptance",
            )
            canvas.is_canceled = lambda: False

            param = EmailParam()
            param.smtp_server = "localhost"
            param.smtp_port = port
            param.email = TEST_USER
            param.smtp_username = TEST_USER
            param.password = TEST_PASSWORD
            param.sender_name = "隔离测试发件人"
            param.max_retries = 0
            component = Email(canvas, "email", param)

            sent = component.invoke(
                to_email="recipient@example.test",
                cc_email="copy@example.test",
                subject="isolated SMTP acceptance",
                content="<p>Chinese body: 中文内容</p>",
            )
            assert sent is True, f"component send failed: {component.output('_ERROR')}"
            assert len(handler.messages) == 1

            message = message_from_bytes(handler.messages[0]["content"])
            subject = str(make_header(decode_header(message["Subject"])))
            text_parts = [
                part.get_payload(decode=True) or b""
                for part in message.walk()
                if part.get_content_maintype() == "text"
            ]
            body = b"\n".join(text_parts).decode("utf-8", errors="replace")
            assert handler.messages[0]["mail_from"] == TEST_USER
            assert handler.messages[0]["rcpt_tos"] == [
                "recipient@example.test",
                "copy@example.test",
            ]
            assert message["To"] == "recipient@example.test"
            assert message["Cc"] == "copy@example.test"
            assert subject == "isolated SMTP acceptance"
            assert "中文内容" in body
            assert component.output("success") is True
            assert auth_mechanisms

            # Verify the SMTP authentication failure path and ensure it never
            # appears as a successfully delivered message.
            param.password = "deliberately-wrong-test-password"
            rejected_component = Email(canvas, "email-rejected", param)
            rejected = rejected_component.invoke(
                to_email="must-not-be-delivered@example.test",
                subject="authentication rejection test",
                content="This must not reach the sink.",
            )
            assert rejected is False
            assert rejected_component.output("success") is False
            assert "Authentication failed" in rejected_component.output("_ERROR")
            assert len(handler.messages) == 1
        finally:
            controller.stop()

    print(
        json.dumps(
            {
                "result": "PASS",
                "accepted_messages": 1,
                "auth_mechanisms_seen": sorted(set(auth_mechanisms)),
                "smtp_security": "STARTTLS with trusted ephemeral certificate",
                "auth_failure_rejected": True,
                "external_delivery": False,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
