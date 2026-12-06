"""Generate local-only CA, leaf certificates and random file secrets; never overwrite.

This does not trust a CA in your OS/browser, register DNS, contact ACME or start services.
"""
from __future__ import annotations
import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path
import os
import secrets
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def write_new(path, value, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.open("xb") as f:
        f.write(value.encode() if isinstance(value, str) else value)
    os.chmod(path, mode)


def key_bytes(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def make_ca(name):
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    dn = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(dn).issuer_name(dn).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=5))
            .not_valid_after(now+timedelta(days=3650)).add_extension(x509.BasicConstraints(ca=True, path_length=0), True)
            .add_extension(x509.KeyUsage(True,False,False,False,False,True,True,False,False), True)
            .sign(key,hashes.SHA256()))
    return key, cert


def leaf(ca_key, ca_cert, name, dns_names, *, server=True, client=False):
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    now = datetime.now(timezone.utc)
    eku = ([ExtendedKeyUsageOID.SERVER_AUTH] if server else []) + ([ExtendedKeyUsageOID.CLIENT_AUTH] if client else [])
    builder = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,name)]))
               .issuer_name(ca_cert.subject).public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(now-timedelta(minutes=5)).not_valid_after(now+timedelta(days=365))
               .add_extension(x509.BasicConstraints(ca=False,path_length=None),True)
               .add_extension(x509.ExtendedKeyUsage(eku),False)
               .add_extension(x509.KeyUsage(True,False,True,False,False,False,False,False,False),True))
    if dns_names:
        builder=builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(d) for d in dns_names]),False)
    return key, builder.sign(ca_key,hashes.SHA256())


def bootstrap(root):
    root=Path(root)
    paths=[root/"secrets",root/"tls",root/".env"]
    if any(p.exists() for p in paths):
        raise RuntimeError("Existing secrets/TLS/.env found: refusing to overwrite or rotate live credentials")
    (root/"secrets").mkdir(parents=True,mode=0o700)
    (root/"tls").mkdir(mode=0o700)
    cert_bytes=lambda c:c.public_bytes(serialization.Encoding.PEM)
    webkey,webca=make_ca("AI Systems Local Development CA")
    leafkey,leafcert=leaf(webkey,webca,"AI Systems Local Gateway",["rag.localhost","api-rag.localhost"])
    write_new(root/"tls/local-ca.crt",cert_bytes(webca))
    write_new(root/"tls/local-ca.key",key_bytes(webkey),0o600)
    write_new(root/"tls/fullchain.pem",cert_bytes(leafcert)+cert_bytes(webca))
    write_new(root/"tls/privkey.pem",key_bytes(leafkey),0o600)
    passwords={name:secrets.token_hex(32) for name in ["rag","postgres_admin","rag_db"]}
    for name,value in passwords.items():
        write_new(root/("secrets/"+name+"_password"),value)
    write_new(root/"secrets/rag_redis_url",f"redis://app:{passwords['rag']}@redis-rag:6379/0")
    write_new(root/"secrets/rag_database_url",f"postgresql+psycopg2://rag_app:{passwords['rag_db']}@postgres-rag:5432/rag")
    write_new(root/"secrets/rag_signing_key",secrets.token_hex(48))
    # Optional provider keys stay disabled until explicitly configured by the operator.
    write_new(root/".env",(root/".env.example").read_text(encoding="utf-8"),0o600)
    print("Generated local TLS and file secrets. No credentials printed. CA trust is a separate operator action.")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory",type=Path,default=Path(__file__).resolve().parent)
    bootstrap(parser.parse_args().directory)
