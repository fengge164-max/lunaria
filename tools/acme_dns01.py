#!/usr/bin/env python3
"""Minimal two-step ACMEv2 DNS-01 client (ES256) using python3-cryptography."""
import base64
import hashlib
import json
import os
import sys
import time
import urllib.request
import urllib.error
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils
from cryptography.x509.oid import NameOID

DIRECTORY_URL = "https://acme-v02.api.letsencrypt.org/directory"
STATE_FILE = Path("/home/ubuntu/projects/lunaria-dev/apps/runtime/private/acme-dns01-state.json")
DOMAINS = ["moon.saandsa.art", "star.saandsa.art"]


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def jwk_es256(pub) -> dict:
    nums = pub.public_numbers()
    return {
        "crv": "P-256",
        "kty": "EC",
        "x": b64u(nums.x.to_bytes(32, "big")),
        "y": b64u(nums.y.to_bytes(32, "big")),
    }


def thumbprint(jwk: dict) -> str:
    canonical = json.dumps(jwk, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return b64u(hashlib.sha256(canonical).digest())


def sign_es256(priv, data: bytes) -> bytes:
    der = priv.sign(data, ec.ECDSA(hashes.SHA256()))
    r, s = utils.decode_dss_signature(der)
    return r.to_bytes(32, "big") + s.to_bytes(32, "big")


class AcmeClient:
    def __init__(self, priv_key, kid=None):
        self.priv = priv_key
        self.jwk = jwk_es256(priv_key.public_key())
        self.kid = kid
        self.opener = urllib.request.build_opener()
        self.dir = json.loads(self.opener.open(DIRECTORY_URL, timeout=15).read().decode())
        self.nonce = None

    def get_nonce(self) -> str:
        if self.nonce:
            n, self.nonce = self.nonce, None
            return n
        req = urllib.request.Request(self.dir["newNonce"], method="HEAD")
        resp = self.opener.open(req, timeout=15)
        return resp.headers["Replay-Nonce"]

    def post(self, url: str, payload, use_jwk=False):
        protected = {"alg": "ES256", "nonce": self.get_nonce(), "url": url}
        if use_jwk:
            protected["jwk"] = self.jwk
        else:
            protected["kid"] = self.kid
        prot_b64 = b64u(json.dumps(protected).encode("utf-8"))
        pay_b64 = "" if payload is None else b64u(json.dumps(payload).encode("utf-8"))
        sig_b64 = b64u(sign_es256(self.priv, f"{prot_b64}.{pay_b64}".encode("ascii")))
        body = json.dumps({"protected": prot_b64, "payload": pay_b64, "signature": sig_b64}).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/jose+json"}, method="POST")
        try:
            resp = self.opener.open(req, timeout=20)
            self.nonce = resp.headers.get("Replay-Nonce")
            raw = resp.read()
            ctype = resp.headers.get("Content-Type", "")
            data = json.loads(raw.decode("utf-8")) if "json" in ctype and raw else raw
            return resp.status, dict(resp.headers), data
        except urllib.error.HTTPError as e:
            self.nonce = e.headers.get("Replay-Nonce")
            err_body = e.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"ACME HTTP {e.code} on {url}: {err_body}") from None


def prepare():
    if STATE_FILE.exists():
        old = json.loads(STATE_FILE.read_text())
        acct_priv = serialization.load_pem_private_key(old["account_key_pem"].encode(), password=None)
        client = AcmeClient(acct_priv, kid=old.get("kid"))
    else:
        acct_priv = ec.generate_private_key(ec.SECP256R1())
        client = AcmeClient(acct_priv)

    if not client.kid:
        _, hdrs, _ = client.post(client.dir["newAccount"], {"termsOfServiceAgreed": True}, use_jwk=True)
        client.kid = hdrs.get("Location") or hdrs.get("location")

    _, hdrs, order = client.post(
        client.dir["newOrder"],
        {"identifiers": [{"type": "dns", "value": d} for d in DOMAINS]},
    )
    order_url = hdrs.get("Location") or hdrs.get("location")
    tp = thumbprint(client.jwk)

    records = []
    for authz_url in order["authorizations"]:
        _, _, authz = client.post(authz_url, None)
        domain = authz["identifier"]["value"]
        chal = next(c for c in authz["challenges"] if c["type"] == "dns-01")
        key_auth = f"{chal['token']}.{tp}"
        txt_val = b64u(hashlib.sha256(key_auth.encode("ascii")).digest())
        records.append({
            "domain": domain,
            "host_record": f"_acme-challenge.{domain.split('.')[0]}",
            "fqdn": f"_acme-challenge.{domain}",
            "txt_value": txt_val,
            "authz_url": authz_url,
            "chal_url": chal["url"],
            "status": authz["status"],
        })

    cert_priv = ec.generate_private_key(ec.SECP256R1())
    state = {
        "account_key_pem": acct_priv.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode(),
        "kid": client.kid,
        "order_url": order_url,
        "finalize_url": order["finalize"],
        "cert_key_pem": cert_priv.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode(),
        "records": records,
    }
    STATE_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(STATE_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)

    for r in records:
        print(f"DOMAIN={r['domain']} | HOST={r['host_record']} | TXT={r['txt_value']} | STATUS={r['status']}")


def finalize(out_dir: str):
    state = json.loads(STATE_FILE.read_text())
    acct_priv = serialization.load_pem_private_key(state["account_key_pem"].encode(), password=None)
    cert_priv = serialization.load_pem_private_key(state["cert_key_pem"].encode(), password=None)
    client = AcmeClient(acct_priv, kid=state["kid"])

    for r in state["records"]:
        _, _, authz = client.post(r["authz_url"], None)
        if authz["status"] != "valid":
            client.post(r["chal_url"], {})

    for r in state["records"]:
        for _ in range(30):
            _, _, authz = client.post(r["authz_url"], None)
            if authz["status"] == "valid":
                print(f"Verified {r['domain']}: valid")
                break
            if authz["status"] == "invalid":
                raise RuntimeError(f"DNS-01 failed for {r['domain']}: {json.dumps(authz)}")
            time.sleep(2)
        else:
            raise RuntimeError(f"Timed out waiting for {r['domain']} authorization")

    csr = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, DOMAINS[0])]))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(d) for d in DOMAINS]), critical=False)
        .sign(cert_priv, hashes.SHA256())
    )
    csr_der = csr.public_bytes(serialization.Encoding.DER)
    client.post(state["finalize_url"], {"csr": b64u(csr_der)})

    cert_url = None
    for _ in range(30):
        _, _, order = client.post(state["order_url"], None)
        if order["status"] == "valid" and order.get("certificate"):
            cert_url = order["certificate"]
            break
        if order["status"] == "invalid":
            raise RuntimeError(f"Order invalid: {json.dumps(order)}")
        time.sleep(2)
    if not cert_url:
        raise RuntimeError("Timed out waiting for certificate URL")

    _, _, pem_bytes = client.post(cert_url, None)
    if isinstance(pem_bytes, dict):
        raise RuntimeError(f"Unexpected JSON from cert_url: {pem_bytes}")

    out = Path(out_dir)
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    (out / "fullchain.pem").write_bytes(pem_bytes)
    (out / "privkey.pem").write_text(state["cert_key_pem"], encoding="utf-8")
    os.chmod(out / "privkey.pem", 0o600)
    print(f"Saved certificate to {out}/fullchain.pem and {out}/privkey.pem")


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "prepare":
        prepare()
    elif cmd == "finalize":
        finalize(sys.argv[2])
    else:
        raise SystemExit(f"Unknown command: {cmd}")
