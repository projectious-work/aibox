"""Pure judgements over an answer. Each returns the list of problems; an empty list is a pass."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

BOOTSTRAP = re.compile(r"^aibox: invalid_input: ([a-z_]+): .+$")
ANSI = re.compile(r"\x1b\[[0-9;]*m")
# Words of the ainfra cases that an answer must not repeat (TH-006). Forged documents carry forge.CANARY instead.
AINFRA_TEXT = ["10.42.0.", "20261224T200000Z", "platform-team", "release-team", "cluster-admin", "team-vault", "node-host-keys", "bao.example.com",
               "deployer", "MCowBQ", "spare-ca"]


@dataclass
class Answer:
    exit: int | None  # None: the time limit of the harness passed
    stdout: bytes
    stderr: bytes
    started: float = 0.0
    ended: float = 0.0

    @property
    def text(self) -> str:
        return ANSI.sub("", (self.stdout + b"\n" + self.stderr).decode(errors="replace"))

    def brief(self) -> dict:
        return {"exit": self.exit, "stdout": self.stdout.decode(errors="replace")[:1500], "stderr": self.stderr.decode(errors="replace")[-700:]}


def parse(answer: Answer, contract) -> tuple[dict | None, list[str]]:
    if answer.exit is None:
        return None, ["the command did not end within the time limit"]
    if not answer.stdout.endswith(b"\n"):
        return None, ["standard output does not end with a newline"]
    try:
        doc = json.loads(answer.stdout)
    except ValueError as exc:
        return None, [f"standard output is not one JSON document: {exc}"]
    problems = [f"schema: /{'/'.join(map(str, e.absolute_path))}: {e.message[:200]}" for e in contract.result_schema.iter_errors(doc)]
    return (doc if isinstance(doc, dict) else None), problems


def refused(answer: Answer, contract, codes: tuple[str, ...], digest: str | None = None, forbidden: list[str] = ()) -> list[str]:
    """TH-003, TH-006 and the error table. More than one code only where READINGS.md says that the contract leaves it open."""
    doc, problems = parse(answer, contract)
    if doc is None:
        return problems
    error = doc.get("error") or {}
    code = error.get("code")
    if code not in codes:
        return problems + [f"code is {code!r}, expected {' or '.join(codes)}"]
    want = contract.errors.get(code)
    if want:
        for key, got in (("outcome", doc.get("outcome")), ("exit", answer.exit), ("category", error.get("category")),
                         ("nextAction", error.get("nextAction")), ("retryable", error.get("retryable"))):
            if got != want[key]:
                problems.append(f"{key} is {got!r}, expected {want[key]!r}")
    elif answer.exit != 2:
        problems.append(f"exit is {answer.exit}, expected 2")
    if "data" in doc:
        problems.append("a refusal has data")
    if digest:
        got = doc.get("inputDigest")
        # Whether an invalid handover counts as read is open (READINGS.md, R-DIGEST-REFUSED); a digest that is there must be right.
        if got != digest and (got is not None or code != "handover_invalid"):
            problems.append(f"inputDigest is {got!r}, expected {digest}")
    text = answer.text.lower()
    problems += [f"the answer repeats the text {word!r}" for word in forbidden if word.lower() in text]
    return problems


def accepted(answer: Answer, contract, trust: str, signers: set[str], files: Path, digest: str, workspace: Path, request_id: str | None = None,
             signers_exact: bool = True) -> list[str]:
    doc, problems = parse(answer, contract)
    if doc is None:
        return problems
    if answer.exit != 0 or doc.get("outcome") != "succeeded":
        return problems + [f"exit {answer.exit}, outcome {doc.get('outcome')!r}, code {(doc.get('error') or {}).get('code')!r}; expected an accepted handover"]
    data = doc.get("data") or {}
    target = json.loads((files / "target.json").read_text())

    def same(label, got, want):
        if got != want:
            problems.append(f"{label} is {str(got)[:300]!r}, expected {str(want)[:300]!r}")
    same("trust", data.get("trust"), trust)
    got = data.get("signers") or []
    if signers_exact or not signers:
        same("signers", sorted(got), sorted(signers))
    elif not got or not set(got) <= signers:
        problems.append(f"signers {got} are not among {sorted(signers)}")
    same("warnings", doc.get("warnings"), [contract.unsigned_warning] if trust == "unsigned" else [])
    same("infrastructure", data.get("infrastructure"), {
        "uri": target["uri"], "deployment": target["deployment"]["name"], "runId": target["run"]["id"],
        "completedAt": target["run"]["completedAt"], "resultDigest": target["result"]["digest"]})
    same("targets", data.get("targets"), target["targets"])
    same("inputDigest", doc.get("inputDigest"), digest)
    same("target", {k: (doc.get("target") or {}).get(k) for k in ("scope", "workspaceRoot")}, {"scope": "local", "workspaceRoot": str(workspace)})
    if doc.get("requestId") == target["run"]["id"]:
        problems.append("requestId is the infrastructure run")
    if request_id is not None:
        same("requestId", doc.get("requestId"), request_id)
    try:
        observed = datetime.fromisoformat(data.get("observedAt", "").replace("Z", "+00:00")).timestamp()
        if answer.started and not answer.started - 2 <= observed <= answer.ended + 2:
            problems.append(f"observedAt {data['observedAt']} is not the time of the command")
    except (TypeError, ValueError) as exc:
        problems.append(f"observedAt is not a time with an offset: {exc}")
    return problems


def usage_error(answer: Answer, reasons: tuple[str, ...] = ("usage_error",)) -> list[str]:
    """settings-and-logging@v2 OUT-007: nothing on standard output, the diagnostic as the last line of standard error, exit 2."""
    problems = []
    if answer.exit != 2:
        problems.append(f"exit is {answer.exit}, expected 2")
    if answer.stdout:
        problems.append("standard output is not empty")
    lines = answer.stderr.decode(errors="replace").rstrip("\n").split("\n")
    match = BOOTSTRAP.match(lines[-1])
    if not match:
        problems.append(f"the last line of standard error is no bootstrap diagnostic: {lines[-1][:200]!r}")
    elif reasons and match.group(1) not in reasons:
        problems.append(f"the reason is {match.group(1)!r}, expected {' or '.join(reasons)}")
    return problems


# TH-008. The wording is not fixed by the contract, so each statement is a set of words within one sentence or list item.
STATEMENTS = {
    "it confirms what the producer recorded": r"\b(producer|ainfra)\b[^.]*\brecord|\brecord(ed|s)?\b[^.]*\b(producer|ainfra)\b",
    "it does not prove that the infrastructure still exists unchanged": r"\b(not|no|never|nothing|neither|nor|cannot)\b[^.]*\b(still|unchanged)\b",
    "it gives no permission": r"\b(not|no|never|nor|neither)\b[^.]*\b(permission|permit|authori[sz])",
}


def statement(text: str) -> list[str]:
    flat = re.sub(r"\s+", " ", ANSI.sub("", text))
    return [f"the text does not say that {label}" for label, pattern in STATEMENTS.items() if not re.search(pattern, flat, re.IGNORECASE)]
