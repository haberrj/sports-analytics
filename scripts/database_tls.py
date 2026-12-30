"""Issue separate self-signed server certificates into isolated Docker volumes."""

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID


def provision(root):
    now = datetime.now(UTC)
    certs = []
    for host in ("accounts", "db"):
        path = root / host
        cert = path / "server.crt"
        key = path / "server.key"
        if not (cert.exists() and key.exists()):
            private = rsa.generate_private_key(public_exponent=65537, key_size=3072)
            who = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)])
            signed = (
                x509.CertificateBuilder()
                .subject_name(who)
                .issuer_name(who)
                .public_key(private.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(minutes=2))
                .not_valid_after(now + timedelta(days=365))
                .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .sign(private, hashes.SHA256())
            )
            key.touch(mode=0o600)
            key.write_bytes(
                private.private_bytes(
                    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
                )
            )
            cert.write_bytes(signed.public_bytes(serialization.Encoding.PEM))
        if os.getuid() == 0:
            os.chown(key, 999, 999)
        key.chmod(0o600)
        certs.append(cert.read_bytes())
    trust = root / "trust" / "servers.crt"
    trust.write_bytes(b"".join(certs))
    trust.chmod(0o644)


if __name__ == "__main__":
    provision(Path("/tls"))
