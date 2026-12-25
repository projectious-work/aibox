"""Creates handovers and target policies with correct digests and signatures, so that a test changes exactly one thing.

Every free text of a forged document contains CANARY, so that a check can see text of the handover in an answer (TH-006).
Keys are created at run time and live only in memory.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

CANARY = "zqx"
PAYLOAD_TYPE = "application/vnd.in-toto+json"
HANDOVER_FILES = ("result.json", "target.json", "provenance.json", "provenance.dsse.json")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def stamp(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def dumps(value) -> bytes:
    return (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode()


def pae(payload_type: str, payload: bytes) -> bytes:
    """Pre-authentication encoding of DSSE v1."""
    kind = payload_type.encode()
    return b"DSSEv1 %d %s %d %s" % (len(kind), kind, len(payload), payload)


def input_digest(directory: Path, policy: Path) -> str:
    """TH-007: SHA-256 over the lines of sha256sum, `<hex>  <name>\\n`; the policy has the name `policy`; an absent envelope has no line."""
    lines = b""
    for name in HANDOVER_FILES:
        if name == "provenance.dsse.json" and not (directory / name).exists():
            continue
        lines += f"{sha256((directory / name).read_bytes())}  {name}\n".encode()
    lines += f"{sha256(policy.read_bytes())}  policy\n".encode()
    return "sha256:" + sha256(lines)


class Signer:
    def __init__(self, name: str = f"{CANARY}-platform"):
        self.name = name
        self.key = Ed25519PrivateKey.generate()

    @property
    def public(self) -> str:
        return base64.b64encode(self.key.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)).decode()

    @property
    def keyid(self) -> str:
        return "sha256:" + sha256(base64.b64decode(self.public))

    def entry(self, **more) -> dict:
        return {"name": self.name, "publicKey": self.public, **more}

    def sign(self, message: bytes) -> str:
        return base64.b64encode(self.key.sign(message)).decode()


def ssh_target() -> dict:
    return {
        "capabilities": ["docker", "ssh"],
        "platforms": [{"os": "linux", "architecture": "amd64"}],
        "endpoints": [{"protocol": "ssh", "network": "private", "address": "zqx-node.example.com", "port": 22, "user": "zqxdeployer",
                       "credential": "zqx-deployer-key", "trust": "zqx-host-keys"}],
        "references": {"credentials": {"zqx-deployer-key": {"type": "ssh-key"}}, "trust": {"zqx-host-keys": {"type": "ssh-known-hosts"}}},
    }


def cluster_target() -> dict:
    return {
        "capabilities": ["kubernetes"],
        "platforms": [{"os": "linux", "architecture": "arm64"}],
        "endpoints": [{"protocol": "kubernetes", "network": "public", "address": "zqx-api.example.com", "port": 6443,
                       "credential": "zqx-cluster-admin", "trust": "zqx-cluster-ca"}],
        "references": {
            "credentials": {"zqx-cluster-admin": {"type": "kubeconfig", "provider": "zqx-vault"}},
            "trust": {"zqx-cluster-ca": {"type": "x509-ca"}},
            "providers": {"zqx-vault": {"type": "openbao", "address": "https://zqx-bao.example.com:8200", "auth": ["jwt"]}},
        },
    }


def digest_of(text: str) -> str:
    return "sha256:" + sha256(text.encode())


class Handover:
    """One handover. Change `result`, `target` and `statement` before `write`; digests and signatures then follow the change.

    Hooks for a defect that the digests must cover: `*_bytes` change the serialised file. Hooks for a wrong digest or statement:
    `late_target` and `late_statement` run after the digests are set. `envelope` replaces how the envelope is made; None means no envelope.
    """

    def __init__(self, signers: list[Signer], completed: datetime | None = None):
        completed = (completed or utcnow() - timedelta(minutes=10)).replace(microsecond=0)
        self.completed = completed
        run_id = f"{CANARY}-run-0123456789abcdef"
        self.signers = list(signers)
        self.result = {
            "schema_version": "2",
            "hosts": {f"{CANARY}-cp-1": {"groups": [f"{CANARY}_servers"], "connection": {"type": "ssh", "address": "zqx-cp.example.com", "user": "zqxadmin", "port": 22}}},
            "targets": {f"{CANARY}-cluster": cluster_target(), f"{CANARY}-runner": ssh_target()},
        }
        deployment = {"name": f"{CANARY}-development", "digest": digest_of("deployment")}
        applied = stamp(completed - timedelta(minutes=2))
        self.target = {
            "apiVersion": "ainfra.target/v1",
            "uri": f"ainfra://{deployment['name']}/runs/{run_id}",
            "deployment": dict(deployment),
            "run": {"id": run_id, "appliedAt": applied, "completedAt": stamp(completed)},
            "result": {"schemaVersion": "2", "digest": ""},
            "targets": None,
        }
        tool = {"version": "1.0.0", "executableDigest": digest_of("ainfra")}
        self.statement = {
            "_type": "https://in-toto.io/Statement/v1",
            "subject": [{"name": "result.json", "digest": {"sha256": ""}}, {"name": "target.json", "digest": {"sha256": ""}}],
            "predicateType": "https://schemas.projectious.work/ainfra/deployment-provenance/v1",
            "predicate": {
                "deployment": dict(deployment),
                "lock": {"digest": digest_of("lock")},
                "template": {"source": f"git::https://git.example.com/{CANARY}.git", "digest": digest_of("template")},
                "inputs": [{"path": f"{CANARY}.tfvars", "digest": digest_of("input")}],
                "plan": {"id": run_id, "intent": "apply", "digest": digest_of("plan"), "recordDigest": digest_of("record")},
                "run": {"id": run_id, "operation": "apply", "state": "succeeded", "plannedAt": stamp(completed - timedelta(minutes=5)),
                        "appliedAt": applied, "completedAt": stamp(completed)},
                "stages": [{"operation": op, "state": "succeeded", "startedAt": stamp(completed - timedelta(minutes=4)), "finishedAt": applied, "ainfra": dict(tool)}
                           for op in ("apply", "output")],
                "evidence": {"files": 3, "digest": digest_of("evidence")},
            },
        }
        self.result_bytes = self.target_bytes = self.provenance_bytes = self.envelope_bytes = lambda data: data
        self.late_target = self.late_statement = lambda doc: None
        self.envelope = self.default_envelope

    @property
    def deployment(self) -> str:
        return self.statement["predicate"]["deployment"]["name"]

    def default_envelope(self, payload: bytes) -> dict | None:
        if not self.signers:
            return None
        message = pae(PAYLOAD_TYPE, payload)
        return envelope(payload, [{"keyid": s.keyid, "sig": s.sign(message)} for s in self.signers])

    def files(self) -> dict[str, bytes]:
        target, statement = copy.deepcopy(self.target), copy.deepcopy(self.statement)
        result = self.result_bytes(dumps(self.result))
        if target["targets"] is None:
            target["targets"] = copy.deepcopy(self.result["targets"])
        target["result"]["digest"] = "sha256:" + sha256(result)
        self.late_target(target)
        target_data = self.target_bytes(dumps(target))
        statement["subject"][0]["digest"]["sha256"] = sha256(result)
        statement["subject"][1]["digest"]["sha256"] = sha256(target_data)
        self.late_statement(statement)
        provenance = self.provenance_bytes(dumps(statement))
        out = {"result.json": result, "target.json": target_data, "provenance.json": provenance}
        env = self.envelope(provenance)
        if env is not None:
            out["provenance.dsse.json"] = self.envelope_bytes(dumps(env))
        return out

    def write(self, directory: Path) -> Path:
        directory.mkdir(parents=True)
        for name, data in self.files().items():
            (directory / name).write_bytes(data)
        return directory


def envelope(payload: bytes, signatures: list[dict]) -> dict:
    return {"payloadType": PAYLOAD_TYPE, "payload": base64.b64encode(payload).decode(), "signatures": signatures}


def policy(deployments: list[str], signers: list[dict] | None, maximum_age: str = "24h", **more) -> dict:
    doc = {"apiVersion": "ainfra.projectious.work/v1", "kind": "TargetPolicy", "deployments": deployments, "maximumAge": maximum_age}
    if signers is not None:
        doc["signers"] = signers
    return {**doc, **more}


def policy_bytes(doc: dict) -> bytes:
    return yaml.safe_dump(doc, sort_keys=False, width=1000).encode()
