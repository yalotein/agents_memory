import base64

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from scripts.acceptance import ragflow_bootstrap as rb


def test_password_payload_round_trip():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = (
        key.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    blob = base64.b64decode(rb.password_payload("s3cret", pem))
    assert base64.b64decode(key.decrypt(blob, padding.PKCS1v15())) == b"s3cret"


def test_otp_key_lowercases_email():
    assert rb.otp_verified_key("Ops@Example.com") == rb.otp_verified_key("ops@example.com")
    assert rb.otp_verified_key("ops@example.com").startswith("otp:register:verified:")


def test_write_secret_fills_empty_and_keeps_mode(tmp_path):
    f = tmp_path / "secrets.env"
    f.write_text("A=1\nRAGFLOW_API_KEY=\n")
    f.chmod(0o600)
    rb.write_secret(f, "RAGFLOW_API_KEY", "ragflow-new")
    assert (
        f.read_text() == "A=1\nRAGFLOW_API_KEY=ragflow-new\n"
        and oct(f.stat().st_mode & 0o777) == "0o600"
    )


def test_write_secret_refuses_existing_value_and_symlink(tmp_path):
    f = tmp_path / "secrets.env"
    f.write_text("RAGFLOW_API_KEY=live\n")
    f.chmod(0o600)
    with pytest.raises(ValueError):
        rb.write_secret(f, "RAGFLOW_API_KEY", "other")
    link = tmp_path / "link.env"
    link.symlink_to(f)
    with pytest.raises(ValueError):
        rb.write_secret(link, "OTHER", "x")


def test_failing_existing_key_changes_nothing(free_port, tmp_path):
    f = tmp_path / "secrets.env"
    f.write_text("RAGFLOW_API_KEY=ragflow-xxxxxxxxxxxxxxxx\n")
    f.chmod(0o600)
    out = rb.bootstrap(
        {
            "RAGFLOW_API_KEY": "ragflow-xxxxxxxxxxxxxxxx",
            "RAGFLOW_BASE_URL": f"http://127.0.0.1:{free_port}",
        },
        secrets_path=f,
    )
    assert out == {
        "ready": False,
        "reason": "existing_key_unusable",
        "token_created": False,
        "provider_added": False,
        "embedding_set": False,
    }
    assert f.read_text() == "RAGFLOW_API_KEY=ragflow-xxxxxxxxxxxxxxxx\n"


def test_missing_inputs_exit_2(monkeypatch, capsys):
    for n in ("RAGFLOW_API_KEY", "AM_RAGFLOW_SERVICE_EMAIL", "AM_RAGFLOW_SERVICE_PASSWORD"):
        monkeypatch.delenv(n, raising=False)
    assert (
        rb.main(["--check"], env={}) == 2 and "AM_RAGFLOW_SERVICE_EMAIL" in capsys.readouterr().err
    )
