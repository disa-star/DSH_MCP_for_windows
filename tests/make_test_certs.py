"""Create throwaway CA/client/server certificates for local mTLS tests.

Uses the Python `cryptography` package already installed for the ContextForge
gateway. Files are written only under the caller's test directory.
"""

import argparse
import datetime
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def name(cn):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def write_key(path, private_key):
    path.write_bytes(private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    ))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", type=Path, required=True)
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--client-san", default="release-test-client.invalid")
    args = parser.parse_args()
    out = args.dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    now = datetime.datetime.now(datetime.timezone.utc)
    ca_key = key()
    ca_name = name("Release Test CA")
    ca = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=2))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(ca_key, hashes.SHA256())
    )
    (out / "test-ca.pem").write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    write_key(out / "test-ca.key", ca_key)

    def leaf(cn, dns_name, usage):
        private_key = key()
        cert = (
            x509.CertificateBuilder()
            .subject_name(name(cn))
            .issuer_name(ca_name)
            .public_key(private_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=2))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(dns_name)]), critical=False)
            .add_extension(x509.ExtendedKeyUsage([usage]), critical=False)
            .sign(ca_key, hashes.SHA256())
        )
        return private_key, cert

    server_key, server_cert = leaf("localhost", args.host, ExtendedKeyUsageOID.SERVER_AUTH)
    client_key, client_cert = leaf("release-test-client", args.client_san, ExtendedKeyUsageOID.CLIENT_AUTH)
    write_key(out / "server.key", server_key)
    (out / "server.pem").write_bytes(server_cert.public_bytes(serialization.Encoding.PEM))
    write_key(out / "client.key", client_key)
    (out / "client.pem").write_bytes(client_cert.public_bytes(serialization.Encoding.PEM))
    print("TEST_FIXTURES_CREATED", out)


if __name__ == "__main__":
    main()
