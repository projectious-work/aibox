"""Commands of scripts/release-v1."""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path

from . import build as candidate
from . import guided, notices, oci, pins
from .core import (
    REPOSITORY,
    ROOT,
    Record,
    Refused,
    git,
    go_env,
    is_prerelease,
    release_dir,
    run,
    sha256_file,
    version_of,
)

GOVULNCHECK = "golang.org/x/vuln/cmd/govulncheck@v1.11.0"
SIGNATURE_NAMESPACE = "aibox-release"


def say(text):
    print(text, flush=True)


def load(a):
    """(version, directory, bundle, record) of a candidate that still equals what was built."""
    version = version_of(a.version)
    directory = release_dir(version, a.dir)
    if not (directory / "release-record.json").is_file():
        raise Refused(f"no candidate in {directory}: run scripts/release-v1 build {version}")
    record = Record(directory)
    if sha256_file(directory / "assets/SHA256SUMS") != record.doc["sha256sums"]:
        raise Refused("SHA256SUMS changed after the build")
    bundle = candidate.verify(version, directory)
    if {f"{r}:{t}": d for r, tags in bundle.tags.items() for t, d in tags.items()} != record.doc["ociArtifacts"]:
        raise Refused("the OCI bundle changed after the build")
    return version, directory, bundle, record


def require_tag(version, record):
    """The tag is annotated, is on the remote and points to a commit with the tree of the candidate (VER-038)."""
    tag = f"v{version}"
    if git("cat-file", "-t", tag, check=False) != "tag":
        raise Refused(f"the annotated tag {tag} does not exist here: create it on the squash commit first")
    if git("rev-parse", f"{tag}^{{tree}}") != record.doc["source"]["tree"]:
        raise Refused(f"the tree of {tag} is not the tree of the candidate: the candidate must be built again from the tagged tree")
    remote = git("ls-remote", "--tags", "origin", f"refs/tags/{tag}").split()
    if not remote or remote[0] != git("rev-parse", tag):
        raise Refused(f"the tag {tag} is not on origin, or it is another one there")


def require_gates(record, waive):
    """Every gate passed, or a person gave the reason why not (VER-041). A waiver is recorded with its reason."""
    waivers = dict(w.partition("=")[::2] for w in waive or [])
    for gate in ("rehearse", "scan", "sign"):
        last = record.last(gate)
        if last and last["outcome"] == "passed":
            continue
        if not waivers.get(gate):
            raise Refused(f"the gate {gate} has not passed ({last['outcome'] if last else 'not run'}): run it, or give the reason with --waive {gate}=REASON")
        record.step(f"waive-{gate}", "waived", reason=waivers[gate], state=last["outcome"] if last else "not run")


def confirm(a, question):
    if a.yes:
        return
    if not sys.stdin.isatty() or input(f"{question} Type yes: ").strip() != "yes":
        raise Refused("not confirmed")


# ------------------------------------------------------------------ preparation
def cmd_notices(a):
    mods = notices.modules()
    if a.write:
        notices.FILE.write_text(notices.render(mods), encoding="utf-8")
        say(f"wrote {notices.FILE.relative_to(ROOT)} ({len(mods)} components)")
    else:
        notices.check(mods)
        say("THIRD-PARTY-NOTICES.md matches the linked modules")


def cmd_pins(a):
    target = ROOT / "features/src/workspace/preview/pins.json"
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "pins.json"
        pins.refresh(out)
        if out.read_bytes() == target.read_bytes():
            say("pins.json matches the release toolchain")
        elif a.write:
            shutil.copyfile(out, target)
            say("wrote features/src/workspace/preview/pins.json")
        else:
            raise Refused("pins.json is stale: run scripts/release-v1 pins --write and commit it")


def cmd_build(a):
    version = version_of(a.version)
    directory = candidate.build(version, release_dir(version, a.dir))
    say(f"candidate v{version}: {directory}")


def cmd_verify(a):
    version, _, bundle, _ = load(a)
    say(f"v{version}: assets, SBOMs, provenance and {len(bundle.tags)} OCI repositories are consistent")


# ------------------------------------------------------------------ gates
def installer(directory, *args, ok=True):
    cp = run(["bash", directory / "assets" / candidate.INSTALLER, *args, "--from", directory / "assets"], check=ok)
    if not ok and cp.returncode == 0:
        raise Refused(f"the installer accepted {' '.join(str(x) for x in args)}")
    return cp.stdout


def rehearse_installer(version, directory, tmp):
    """F09 on a disposable prefix: dry run, install, check, update, version, help, uninstall; user data stays."""
    prefix = Path(tmp) / "prefix"
    at = ("--prefix", prefix)
    installer(directory, "install", "--version", version, "--dry-run", *at)
    if prefix.exists():
        raise Refused("the dry run of the installer wrote files")
    installer(directory, "install", *at)
    binary = prefix / "bin/aibox"
    if run([binary, "--version"]).stdout.strip() != version or "Usage: aibox" not in run([binary, "help"]).stdout:
        raise Refused("the installed aibox does not answer --version and help")
    run(["bash", "-c", '. "$1" && COMP_WORDS=(aibox ins) COMP_CWORD=1 && _aibox && [ "${COMPREPLY[*]}" = inspect ]', "_",
         prefix / "share/bash-completion/completions/aibox"])
    if "up to date" not in installer(directory, "check", *at) or "up to date" not in installer(directory, "update", *at):
        raise Refused("check and update do not recognise the installed version")
    data = prefix / "share/aibox/user-data"
    data.write_text("keep")
    installer(directory, "uninstall", "--dry-run", *at)
    if not binary.exists():
        raise Refused("the dry run of uninstall removed the executable")
    installer(directory, "uninstall", *at)
    if binary.exists() or not data.exists():
        raise Refused("uninstall left the executable or removed a file it does not own")
    binary.write_text("another aibox")
    installer(directory, "install", *at, ok=False)
    installer(directory, "install", "--replace-other", *at)
    if (prefix / "bin/aibox.before-v1").read_text() != "another aibox":
        raise Refused("the replaced executable was not kept")


def rehearse_registry(bundle, tmp):
    """Publishes into an empty loopback registry, repeats it, reads everything back and applies a Template from it."""
    target = oci.Bundle(Path(tmp) / "registry")
    with oci.LoopbackRegistry(target) as host:
        client = oci.Client(host)
        rows = oci.plan(client, bundle)
        if {r[3] for r in rows} != {"new"}:
            raise Refused("an empty registry reports published artifacts")
        written = oci.publish(client, bundle, rows, log=lambda _: None)
        if oci.publish(client, bundle, oci.plan(client, bundle), log=lambda _: None):
            raise Refused("a repeated publication changes the registry")
        failed = oci.verify_published(client, bundle)
        if failed:
            raise Refused(f"the registry does not return what was published: {failed}")
        work = Path(tmp) / "cli-work"
        work.mkdir()
        cli = candidate.devcontainer_cli(work)
        env = {"HOME": str(work)}
        run([*cli, "features", "info", "manifest", f"{host}/{candidate.FEATURES}/workspace/terminal:1"], env=env)
        project = Path(tmp) / "project"
        project.mkdir()
        run([*cli, "templates", "apply", "--workspace-folder", project, "--template-id", f"{host}/{candidate.TEMPLATES}/minimal:1",
             "--template-args", '{"harness": "none"}'], env=env)
        if not (project / ".devcontainer/devcontainer.json").is_file():
            raise Refused("the published Template was not applied")
    return written


def cmd_rehearse(a):
    version, directory, bundle, record = load(a)
    try:
        with tempfile.TemporaryDirectory(prefix="aibox-rehearsal-") as tmp:
            rehearse_installer(version, directory, tmp)
            say("installer: install, check, update, uninstall, dry runs and a foreign aibox passed")
            written = rehearse_registry(bundle, tmp)
            say(f"registry: {written} tags published, repeated without a change and read back; a Template was applied")
    except Refused as exc:
        record.step("rehearse", "failed", reason=str(exc))
        raise
    record.step("rehearse", "passed", tags=written, platform="-".join(candidate.native_target()))


def cmd_scan(a):
    version, directory, _, record = load(a)
    evidence = directory / "govulncheck.txt"
    if git("rev-parse", "HEAD^{tree}") != record.doc["source"]["tree"]:
        raise Refused("HEAD is not the tree of the candidate")
    cp = run(["go", "run", GOVULNCHECK, "./cmd/..."], env=go_env(), check=False)
    evidence.write_text(cp.stdout + cp.stderr, encoding="utf-8")
    # `go run` ends with 1 for every failure of the program and prints its real status.
    if cp.returncode == 0:
        record.step("scan", "passed", tool=GOVULNCHECK, evidence=evidence.name)
        return say(f"govulncheck found no vulnerability that aibox v{version} reaches")
    found = "Your code is affected by" in cp.stdout
    record.step("scan", "failed" if found else "error", tool=GOVULNCHECK, evidence=evidence.name)
    raise Refused(f"govulncheck {'found reachable vulnerabilities' if found else 'could not run'}: read {evidence}")


def cmd_sign(a):
    _, directory, _, record = load(a)
    sums = directory / "assets/SHA256SUMS"
    signature = sums.with_name("SHA256SUMS.sig")
    if signature.exists():
        raise Refused(f"{signature} exists")
    # ssh-keygen asks for the passphrase or the touch itself, so it keeps the terminal.
    import subprocess
    if subprocess.run(["ssh-keygen", "-Y", "sign", "-f", str(a.key), "-n", SIGNATURE_NAMESPACE, str(sums)], check=False).returncode != 0:
        raise Refused("ssh-keygen did not sign")
    fingerprint = run(["ssh-keygen", "-l", "-f", a.key]).stdout.split()[1]
    record.step("sign", "passed", key=fingerprint)
    say(f"signed with {fingerprint}")


# ------------------------------------------------------------------ publication
def cmd_publish_oci(a):
    version, _, bundle, record = load(a)
    host = a.registry or candidate.REGISTRY
    credentials = None
    if os.environ.get("AIBOX_REGISTRY_TOKEN"):
        credentials = (os.environ.get("AIBOX_REGISTRY_USER") or "token", os.environ["AIBOX_REGISTRY_TOKEN"])
    elif host.split(":")[0] != "localhost":
        credentials = oci.docker_credentials(host)
    client = oci.Client(host, credentials)
    rows = oci.plan(client, bundle)
    count = {s: sum(r[3] == s for r in rows) for s in ("new", "same", "move", "conflict")}
    for repository, tag, digest, state in rows:
        if state in ("move", "conflict") or a.dry_run:
            say(f"{state:8} {host}/{repository}:{tag} {digest}")
    say(f"{host}: {len(bundle.tags)} repositories, {count['new']} new tags, {count['same']} unchanged, {count['move']} moved, {count['conflict']} conflicts")
    if a.dry_run:
        if not credentials:
            say("not logged in: a private package looks like a new one")
        if count["conflict"]:
            raise Refused("published versions are immutable and differ from the candidate")
        return
    if not credentials and host.split(":")[0] != "localhost":
        raise Refused(f"no credentials for {host}: run docker login {host}, or set AIBOX_REGISTRY_USER and AIBOX_REGISTRY_TOKEN")
    require_tag(version, record)
    require_gates(record, a.waive)
    confirm(a, f"Publish {len(rows) - count['same']} tags to {host}?")
    try:
        written = oci.publish(client, bundle, rows, log=say)
    except Refused as exc:
        record.step("publish-oci", "failed", registry=host, reason=str(exc))
        raise
    record.step("publish-oci", "passed", registry=host, tags=written)
    say("GitHub creates every new package as private. Run scripts/release-v1 visibility " + version + " for the pages where the owner makes them public.")


def private_packages(bundle):
    client = oci.Client(candidate.REGISTRY)
    items = sorted(bundle.tags.items())
    found = oci.each(lambda item: client.digest_of(item[0], min(item[1])), items)
    return [repository for (repository, _), digest in zip(items, found) if digest is None]


def cmd_visibility(a):
    _, _, bundle, _ = load(a)
    hidden = private_packages(bundle)
    for repository in hidden:
        owner, _, package = repository.partition("/")
        say(f"https://github.com/orgs/{owner}/packages/container/{package.replace('/', '%2F')}/settings")
    say(f"{len(hidden)} of {len(bundle.tags)} packages cannot be read without a login")


def cmd_publish_github(a):
    version, directory, _, record = load(a)
    assets = sorted((directory / "assets").iterdir())
    tag = f"v{version}"
    # Never "latest" by itself: the install script and the updater of v0 follow that link and know only v0 archives.
    create = ["gh", "release", "create", tag, "--repo", REPOSITORY, "--verify-tag", "--draft", "--latest=false", "--title", f"aibox {tag}",
              "--notes-file", ROOT / "release-notes" / f"{tag}.md", *(["--prerelease"] if is_prerelease(version) else []), *assets]
    if a.dry_run:
        say(" ".join(str(x) for x in create))
        return
    require_tag(version, record)
    require_gates(record, a.waive)
    confirm(a, f"Create the GitHub release {tag} with {len(assets)} files?")
    run(create)
    with tempfile.TemporaryDirectory() as tmp:
        run(["gh", "release", "download", tag, "--repo", REPOSITORY, "--dir", tmp])
        different = [p.name for p in assets if not (Path(tmp) / p.name).is_file() or sha256_file(Path(tmp) / p.name) != sha256_file(p)]
    if different:
        record.step("publish-github", "failed", reason=f"uploaded files differ: {different}")
        raise Refused(f"the draft {tag} holds other bytes for {different}: it stays a draft")
    run(["gh", "release", "edit", tag, "--repo", REPOSITORY, "--draft=false", "--latest=false"])
    record.step("publish-github", "passed", assets=len(assets))
    say(f"https://github.com/{REPOSITORY}/releases/tag/{tag}")


def cmd_verify_published(a):
    """Downloads everything without credentials and compares it with the candidate."""
    version, directory, bundle, record = load(a)
    import urllib.error
    import urllib.request
    failed = {}
    for path in sorted((directory / "assets").iterdir()):
        try:
            with urllib.request.urlopen(f"https://github.com/{REPOSITORY}/releases/download/v{version}/{path.name}", timeout=300) as resp:
                if resp.read() != path.read_bytes():
                    failed[path.name] = "other content"
        except (urllib.error.URLError, OSError) as exc:
            failed[path.name] = str(exc)
    failed.update(oci.verify_published(oci.Client(candidate.REGISTRY), bundle))
    with tempfile.TemporaryDirectory() as tmp:
        cp = run(["bash", ROOT / "scripts/install-v1.sh", "install", "--version", version, "--prefix", Path(tmp) / "prefix"], check=False)
        if cp.returncode:
            failed["installer"] = cp.stderr.strip()
    record.step("verify-published", "failed" if failed else "passed", failures=failed)
    for name, reason in failed.items():
        say(f"FAILED {name}: {reason}")
    if failed:
        raise Refused(f"{len(failed)} published artifacts do not pass")
    say(f"v{version}: every published file and OCI artifact equals the candidate, and the installer works")


def parser():
    p = argparse.ArgumentParser(prog="release-v1", description="Local release flow of the aibox v1 line. Read docs/engineering/v1-release-process.md first.")
    sub = p.add_subparsers(dest="command", required=True)

    def add(name, func, text, version=True, directory=True):
        s = sub.add_parser(name, help=text, description=text)
        if version:
            s.add_argument("version")
        if version and directory:
            s.add_argument("--dir", help="candidate directory (default: dist/release/v<version>)")
        s.set_defaults(func=func)
        return s
    s = add("prepare", guided.prepare, "guided: tools, clean clone, candidate, gates, documentation rehearsal, signature; publishes nothing", directory=False)
    s.add_argument("--key", help="SSH key for the signature (default: the first of id_ed25519, id_ecdsa, id_rsa in ~/.ssh)")
    s.add_argument("--unsigned", metavar="REASON", help="release without a signature; recorded")
    g = add("publish", guided.publish, "guided: every publication step in order, each with a question; can be repeated", directory=False)
    g.add_argument("--dry-run", action="store_true", help="only show which steps are open")
    for q in (s, g):
        q.add_argument("--commit", help="release commit, when scripts/release_v1/releases/ has no file for the version")
    for name, func, text in (("notices", cmd_notices, "check or write THIRD-PARTY-NOTICES.md"), ("pins", cmd_pins, "check or write the digests of workspace/preview")):
        add(name, func, text, version=False).add_argument("--write", action="store_true")
    add("build", cmd_build, "build the candidate from the clean HEAD; publishes nothing")
    add("verify", cmd_verify, "check a candidate against itself, offline")
    add("rehearse", cmd_rehearse, "gate: installer on a disposable prefix, publication to a loopback registry")
    add("scan", cmd_scan, "gate: govulncheck over the source of the candidate (needs vuln.go.dev)")
    add("sign", cmd_sign, "gate: sign SHA256SUMS with an SSH key").add_argument("--key", required=True, type=Path)
    s = add("publish-oci", cmd_publish_oci, "copy Features, Templates and the preview image to the registry")
    s.add_argument("--registry", help="another registry host (default ghcr.io)")
    g = add("publish-github", cmd_publish_github, "create the GitHub release from the tag and the candidate files")
    for q in (s, g):
        q.add_argument("--dry-run", action="store_true")
        q.add_argument("--yes", action="store_true", help="do not ask")
        q.add_argument("--waive", action="append", metavar="GATE=REASON", help="publish without a passed gate (rehearse, scan, sign); recorded")
    add("visibility", cmd_visibility, "list the packages that are still private")
    add("verify-published", cmd_verify_published, "download everything without credentials and compare it")
    return p


def main(argv=None):
    a = parser().parse_args(argv)
    try:
        a.func(a)
        return 0
    except Refused as exc:
        print(f"release-v1: {exc}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nrelease-v1: interrupted", file=sys.stderr)
        return 1
