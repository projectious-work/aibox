"""The candidate: executables, archives, completions, OCI bundle, SBOMs, provenance, checksums and the docs candidate record."""
from __future__ import annotations

import gzip
import io
import json
import re
import shutil
import tarfile
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import notices, oci
from .core import GO_TOOLCHAIN, REPOSITORY, ROOT, TARGETS, Record, Refused, git, go_env, head, is_prerelease, read_json, run, sha256, sha256_file, write_json

REGISTRY = "ghcr.io"
OWNER = REPOSITORY.split("/")[0]
FEATURES = f"{OWNER}/aibox-features"
TEMPLATES = f"{OWNER}/aibox-templates"
PREVIEW_IMAGE = f"{OWNER}/aibox-preview"
FEATURE_BINARIES = ("aibox", "aibox-agent-signal", "aibox-audio", "aibox-copy", "aibox-harness", "aibox-pdf-server", "aibox-preview", "aibox-review",
                    "aibox-sidebar", "aibox-status", "aibox-tex", "aibox-theme", "aibox-tmux")
PINNED = ("aibox-preview", "aibox-tex", "aibox-copy", "aibox-pdf-server")
CLI_ARCHIVE = ROOT / "tools/vendor/devcontainer-cli-0.89.0.tgz"
CLI_SHA256 = "49c7d71d40058f89e1fd8b019a193ed4215b7fc773c0f6273f7032a46cd33f4b"
INSTALLER = "aibox-install.sh"


def archive_name(version, goos, goarch):
    return f"aibox-v{version}-{goos}-{goarch}.tar.gz"


def notes_page_source(version):
    return ROOT / "docs-site/content/changelog" / f"release-v{version.replace('.', '-')}.md"


def preflight(version):
    """Everything that can be refused before the first build. Returns the identity of HEAD."""
    source = head()
    notes = ROOT / "release-notes" / f"v{version}.md"
    for path in (notes, notes_page_source(version)):
        if not path.is_file():
            raise Refused(f"{path.relative_to(ROOT)} is missing")
        if f"v{version}" not in path.read_text(encoding="utf-8"):
            raise Refused(f"{path.relative_to(ROOT)} does not name v{version}")
    if git("tag", "--list", f"v{version}") or git("ls-remote", "--tags", "origin", f"refs/tags/v{version}"):
        raise Refused(f"the tag v{version} exists: a release is never rebuilt, use the next version")
    goversion = run(["go", "version"], env=go_env()).stdout.split()[2]
    if goversion != GO_TOOLCHAIN:
        raise Refused(f"the release needs {GO_TOOLCHAIN}, found {goversion}")
    run(["node", ROOT / "scripts/v1-05-features.mjs", "check", "--complete"])
    notices.check(notices.modules())
    return source


# ------------------------------------------------------------------ executables
def go_build(name, goos, goarch, out, version=None):
    ldflags = "-s -w -buildid=" + (f" -X main.version={version}" if version else "")
    run(["go", "build", "-trimpath", "-buildvcs=false", "-ldflags", ldflags, "-o", out, f"./cmd/{name}"], env=go_env(goos, goarch))


def build_executables(version, work):
    """The host executables (they print the product version) and the executables of the Features (they print their Feature version)."""
    host, feature = work / "host", work / "feature-bin"
    host.mkdir()
    feature.mkdir()
    jobs = [("aibox", o, a, host / f"aibox-{o}-{a}", version) for o, a in TARGETS]
    jobs += [(b, "linux", a, feature / f"{b}-linux-{a}", None) for b in FEATURE_BINARIES for a in ("amd64", "arm64")]
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda j: go_build(*j), jobs))
    return host, feature


def check_pins(feature_bin):
    """The Feature workspace/preview names the digests of its executables: they must be the ones built now (PV-007)."""
    pins = {i["name"]: i for i in read_json(ROOT / "features/src/workspace/preview/pins.json")["items"]}
    stale = [f"{n}/{a}" for n in PINNED for a in ("amd64", "arm64") if pins[n]["sha256"][a] != sha256_file(feature_bin / f"{n}-linux-{a}")]
    if stale:
        raise Refused(f"features/src/workspace/preview/pins.json is stale for {', '.join(stale)}: run scripts/release-v1 pins --write and commit it")


def native_target():
    import platform
    return {"Darwin": "darwin", "Linux": "linux"}.get(platform.system(), ""), {"x86_64": "amd64", "arm64": "arm64", "aarch64": "arm64"}.get(platform.machine(), "")


def native_binary(host):
    path = host / "aibox-{}-{}".format(*native_target())
    if not path.is_file():
        raise Refused("the release is built on linux or darwin, amd64 or arm64")
    return path


# ------------------------------------------------------------------ completions
def commands_of(help_text):
    """{command words: [flags]} from the usage text that the executable prints."""
    usage = help_text[help_text.index("Usage:") + 6:]
    commands, current, selectors, in_selectors = {}, None, [], False
    for line in usage.splitlines():
        text = line.strip()
        m = re.match(r"^aibox ((?:[a-z]+)(?: [a-z]+)*)", text)
        if m:
            current, in_selectors = commands.setdefault(m.group(1), []), False
        elif text.startswith("SELECTORS:"):
            in_selectors = True
        elif not text:
            continue
        target = selectors if in_selectors else current
        if target is None:
            break
        target += [f for f in re.findall(r"--[a-z][a-z-]*", text) if f not in target]
        if not in_selectors and "[SELECTORS]" in text:
            current.append("SELECTORS")
    if not commands or not selectors:
        raise Refused("the usage text of aibox could not be read")
    return {c: sorted({f for f in flags if f != "SELECTORS"} | set(selectors if "SELECTORS" in flags else [])) for c, flags in commands.items()}


def completions(help_text):
    commands = commands_of(help_text)
    first = sorted({c.split()[0] for c in commands})
    second = {}
    for c in commands:
        if " " in c:
            second.setdefault(c.split()[0], []).append(c.split()[1])
    flags = {}
    for c, f in commands.items():
        flags.setdefault(c.split()[0], set()).update(f)
    cases = "".join(f"    {c}) words=\"{' '.join(sorted(second.get(c, [])) + sorted(flags[c]))}\" ;;\n" for c in first)
    bash = ("# Generated from `aibox help` at release time.\n_aibox() {\n  local cur=\"${COMP_WORDS[COMP_CWORD]}\" words=\"\"\n"
            f"  if [ \"$COMP_CWORD\" -eq 1 ]; then\n    words=\"{' '.join(first)}\"\n  else\n    case \"${{COMP_WORDS[1]}}\" in\n" + cases.replace("    ", "      ")
            + "    esac\n  fi\n  COMPREPLY=($(compgen -W \"$words\" -- \"$cur\"))\n}\ncomplete -o default -F _aibox aibox\n")
    zsh = ("#compdef aibox\n# Generated from `aibox help` at release time.\nlocal -a words_\nif (( CURRENT == 2 )); then\n"
           f"  words_=({' '.join(first)})\nelse\n  case \"${{words[2]}}\" in\n"
           + "".join(f"    {c}) words_=({' '.join(sorted(second.get(c, [])) + sorted(flags[c]))}) ;;\n" for c in first)
           + "  esac\nfi\ncompadd -- $words_\n(( CURRENT > 2 )) && _files\nreturn 0\n")
    fish = "# Generated from `aibox help` at release time.\n" + f"complete -c aibox -n __fish_use_subcommand -f -a '{' '.join(first)}'\n"
    for c in first:
        if c in second:
            fish += f"complete -c aibox -n '__fish_seen_subcommand_from {c}' -a '{' '.join(sorted(second[c]))}'\n"
        fish += "".join(f"complete -c aibox -n '__fish_seen_subcommand_from {c}' -l {f[2:]}\n" for f in sorted(flags[c]))
    return {"completions/aibox.bash": bash, "completions/_aibox": zsh, "completions/aibox.fish": fish}


# ------------------------------------------------------------------ archives
def tar_gz(path, top, files, epoch):
    """A reproducible .tar.gz of {name: (bytes, mode)} below one top directory."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for name, (data, mode) in sorted(files.items()):
            info = tarfile.TarInfo(f"{top}/{name}")
            info.size, info.mode, info.mtime = len(data), mode, epoch
            tar.addfile(info, io.BytesIO(data))
    with open(path, "wb") as out, gzip.GzipFile(filename="", fileobj=out, mode="wb", mtime=epoch) as gz:
        gz.write(raw.getvalue())


def write_archives(version, host, out, epoch):
    native = run([native_binary(host), "help"]).stdout
    common = {name: (text.encode(), 0o644) for name, text in completions(native).items()}
    for name in ("LICENSE", "THIRD-PARTY-NOTICES.md"):
        common[name] = ((ROOT / name).read_bytes(), 0o644)
    for goos, goarch in TARGETS:
        name = archive_name(version, goos, goarch)
        files = {**common, "bin/aibox": ((host / f"aibox-{goos}-{goarch}").read_bytes(), 0o755)}
        tar_gz(out / name, name[:-len(".tar.gz")], files, epoch)


# ------------------------------------------------------------------ OCI bundle
def devcontainer_cli(work):
    """The vendored, digest-checked Dev Container CLI as a command prefix."""
    if sha256_file(CLI_ARCHIVE) != CLI_SHA256:
        raise Refused(f"{CLI_ARCHIVE} does not have the expected digest")
    target = work / "cli"
    target.mkdir()
    run(["tar", "-xzf", CLI_ARCHIVE, "-C", target])
    return ["node", target / "package" / "devcontainer.js"]


def add_licences(stage):
    """Packages that ship our executables also ship the licence and the notices of what is linked into them."""
    for binaries in stage.glob("*/*/bin"):
        for name in ("LICENSE", "THIRD-PARTY-NOTICES.md"):
            shutil.copyfile(ROOT / name, binaries.parent / name)


def build_bundle(directory, feature_bin, work):
    """Publishes the Features, the Templates and the preview image into a loopback registry that writes the bundle."""
    stage = work / "stage"
    staged = run(["node", ROOT / "scripts/v1-05-features.mjs", "stage", "--registry", f"{REGISTRY}/{FEATURES}", "--out", stage,
                  "--runtime-bin-dir", feature_bin]).stdout
    add_licences(stage)
    templates = work / "templates"
    shutil.copytree(ROOT / "templates/src", templates)
    cli = devcontainer_cli(work)
    bundle = oci.Bundle(directory)
    # The CLI names its temporary directory after the time only: with a directory of its own, two builds cannot mix.
    (work / "tmp").mkdir()
    env = {"HOME": str(work), "DOCKER_CONFIG": str(work / "no-docker-config"), "TMPDIR": str(work / "tmp")}
    with oci.LoopbackRegistry(bundle) as host:
        for line in staged.splitlines():
            _, namespace, path = line.split("\t")
            run([*cli, "features", "publish", "--registry", host, "--namespace", namespace, path], env=env)
        run([*cli, "templates", "publish", "--registry", host, "--namespace", TEMPLATES, templates], env=env)
        image = work / "image"
        # SOURCE_DATE_EPOCH=0 as in the gate: the digest equals the pin preview-sidecar-image.
        run(["python3", ROOT / "scripts/preview-image.py", "build", "--containerfile", ROOT / "features/src/workspace/preview/share/image/Containerfile",
             "--bin-dir", feature_bin, "--out", image], env={"SOURCE_DATE_EPOCH": "0"})
        digest = run(["python3", ROOT / "scripts/preview-image.py", "push", "--layout", image, "--registry", host, "--repo", PREVIEW_IMAGE]).stdout.strip()
        # This version is the version of the image (pins.json), not of the product.
        bundle.tags.setdefault(PREVIEW_IMAGE, {})["1.0.0"] = digest
    bundle.normalise()
    return bundle


def owned_features():
    """{id: [executables it ships]} of every Feature that aibox publishes, from the catalog code itself."""
    module = json.dumps((ROOT / "scripts/v1-05-features.mjs").as_uri())
    code = (f"import {{loadCatalog, shippedFeatures}} from {module};"
            "console.log(JSON.stringify(Object.fromEntries(loadCatalog().features.filter((f) => f.owner === 'aibox')"
            ".map((f) => [f.id, shippedFeatures.get(f.id)?.binaries ?? []]))))")
    return json.loads(run(["node", "--input-type=module", "-e", code]).stdout)


def expected_repositories():
    """The repositories a complete bundle holds, from the catalog and the Template sources."""
    owned = owned_features()
    names = {f"{FEATURES}/{i}" for i in owned} | {f"{TEMPLATES}/{p.name}" for p in (ROOT / "templates/src").iterdir()} | {PREVIEW_IMAGE, TEMPLATES}
    # The CLI also writes the collection metadata of every namespace.
    return names | {"/".join([FEATURES, *i.split("/")[:-1]]) for i in owned}


# ------------------------------------------------------------------ SBOM and provenance
def spdx_id(text):
    return "SPDXRef-" + re.sub(r"[^A-Za-z0-9.-]+", "-", text)


def module_packages(mods):
    rows = []
    for m in mods:
        std = m["path"] == "Go standard library"
        purl = f"pkg:golang/stdlib@{m['version']}" if std else f"pkg:golang/{m['path']}@{m['version']}"
        rows.append({"SPDXID": spdx_id(f"module-{m['path']}-{m['version']}"), "name": "stdlib" if std else m["path"], "versionInfo": m["version"],
                     "downloadLocation": "NOASSERTION", "filesAnalyzed": False, "licenseConcluded": m["licence"], "licenseDeclared": m["licence"],
                     "copyrightText": "NOASSERTION", "externalRefs": [{"referenceCategory": "PACKAGE-MANAGER", "referenceType": "purl", "referenceLocator": purl}]})
    return rows


def spdx(name, subjects, mods, epoch):
    """SPDX 2.3. subjects: [(name, version, sha256 hex, [module paths linked into it])]."""
    from datetime import datetime, timezone
    packages, relations, used = [], [], set()
    by_path = {m["path"]: spdx_id(f"module-{m['path']}-{m['version']}") for m in mods}
    for title, version, digest, linked in subjects:
        ident = spdx_id(f"artifact-{title}")
        packages.append({"SPDXID": ident, "name": title, "versionInfo": version, "downloadLocation": "NOASSERTION", "filesAnalyzed": False,
                         "licenseConcluded": "NOASSERTION", "licenseDeclared": "MIT", "copyrightText": "NOASSERTION",
                         "checksums": [{"algorithm": "SHA256", "checksumValue": digest}]})
        relations.append({"spdxElementId": "SPDXRef-DOCUMENT", "relationshipType": "DESCRIBES", "relatedSpdxElement": ident})
        for path in linked:
            used.add(path)
            relations.append({"spdxElementId": ident, "relationshipType": "CONTAINS", "relatedSpdxElement": by_path[path]})
    packages += module_packages([m for m in mods if m["path"] in used])
    seal = sha256(json.dumps([name, [s[2] for s in subjects]]).encode())
    return {"spdxVersion": "SPDX-2.3", "dataLicense": "CC0-1.0", "SPDXID": "SPDXRef-DOCUMENT", "name": name,
            "documentNamespace": f"https://github.com/{REPOSITORY}/spdx/{name}-{seal[:32]}",
            "creationInfo": {"created": datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                             "creators": ["Organization: projectious.work", "Tool: aibox-scripts-release-v1"]},
            "packages": packages, "relationships": relations}


def linked_modules(binaries):
    return sorted({"Go standard library"} | {p for b in binaries for p, _ in notices.by_binary(b)})


def write_sboms(version, out, host, feature_bin, bundle, mods, epoch):
    for goos, goarch in TARGETS:
        name = archive_name(version, goos, goarch)
        doc = spdx(name, [(name, version, sha256_file(out / name), linked_modules([host / f"aibox-{goos}-{goarch}"]))], mods, epoch)
        write_json(out / (name[:-len(".tar.gz")] + ".spdx.json"), doc)
    shipped = owned_features()
    subjects = []
    for repository, tags in sorted(bundle.tags.items()):
        binaries = ["aibox-pdf-server"] if repository == PREVIEW_IMAGE else shipped.get(repository[len(FEATURES) + 1:], []) if repository.startswith(FEATURES + "/") else []
        linked = linked_modules([feature_bin / f"{b}-linux-{a}" for b in binaries for a in ("amd64", "arm64")]) if binaries else []
        full = sorted(t for t in tags if oci.IMMUTABLE_TAG.match(t))
        tag = full[0] if full else min(tags)
        subjects.append((f"{REGISTRY}/{repository}", tag, tags[tag][7:], linked))
    write_json(out / f"aibox-v{version}-oci.spdx.json", spdx(f"aibox-v{version}-oci", subjects, mods, epoch))


def write_provenance(version, out, bundle, source, mods):
    """An in-toto statement with SLSA provenance v1. A local build: it is only as trustworthy as the signature over SHA256SUMS."""
    subjects = [{"name": p.name, "digest": {"sha256": sha256_file(p)}} for p in sorted(out.iterdir()) if p.is_file()]
    subjects += [{"name": f"{REGISTRY}/{r}:{t}", "digest": {"sha256": d[7:]}} for r, tags in sorted(bundle.tags.items()) for t, d in sorted(tags.items())]
    dependencies = [{"uri": f"git+https://github.com/{REPOSITORY}", "digest": {"gitCommit": source["commit"], "gitTree": source["tree"]}},
                    {"uri": "file:tools/vendor/devcontainer-cli-0.89.0.tgz", "digest": {"sha256": CLI_SHA256}}]
    dependencies += [{"uri": f"pkg:golang/{m['path']}@{m['version']}"} for m in mods if m["path"] != "Go standard library"]
    write_json(out / f"aibox-v{version}.provenance.json", {
        "_type": "https://in-toto.io/Statement/v1", "subject": subjects, "predicateType": "https://slsa.dev/provenance/v1",
        "predicate": {"buildDefinition": {"buildType": f"https://github.com/{REPOSITORY}/blob/main/docs/engineering/v1-release-process.md",
                                          "externalParameters": {"version": version},
                                          "internalParameters": {"goToolchain": GO_TOOLCHAIN, "node": run(["node", "--version"]).stdout.strip()},
                                          "resolvedDependencies": dependencies},
                      "runDetails": {"builder": {"id": f"https://github.com/{REPOSITORY}/blob/main/scripts/release-v1"}}}})


# ------------------------------------------------------------------ checksums, verification, the whole build
def write_checksums(out):
    lines = [f"{sha256_file(p)}  {p.name}\n" for p in sorted(out.iterdir()) if p.is_file() and not p.name.startswith("SHA256SUMS")]
    (out / "SHA256SUMS").write_text("".join(lines), encoding="utf-8")


def asset_names(version):
    names = {INSTALLER, f"aibox-v{version}-oci.spdx.json", f"aibox-v{version}.provenance.json", "LICENSE", "THIRD-PARTY-NOTICES.md"}
    for goos, goarch in TARGETS:
        name = archive_name(version, goos, goarch)
        names |= {name, name[:-len(".tar.gz")] + ".spdx.json"}
    return names


def verify(version, directory):
    """Checks a candidate directory against itself: file set, checksums, archives, version output, SBOM and provenance subjects, bundle."""
    directory = Path(directory)
    assets = directory / "assets"
    sums = {}
    for line in (assets / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        digest, _, name = line.partition("  ")
        sums[name] = digest
    present = {p.name for p in assets.iterdir() if not p.name.startswith("SHA256SUMS")}
    if set(sums) != present or present != asset_names(version):
        raise Refused(f"the assets are not the expected set: {sorted(set(sums) ^ asset_names(version) | present ^ asset_names(version))}")
    wrong = [n for n, d in sums.items() if sha256_file(assets / n) != d]
    if wrong:
        raise Refused(f"checksum mismatch: {', '.join(sorted(wrong))}")
    for goos, goarch in TARGETS:
        name = archive_name(version, goos, goarch)
        top = name[:-len(".tar.gz")]
        with tarfile.open(assets / name) as tar:
            members = set(tar.getnames())
            for needed in ("bin/aibox", "LICENSE", "THIRD-PARTY-NOTICES.md"):
                if f"{top}/{needed}" not in members:
                    raise Refused(f"{name} lacks {needed}")
            if (goos, goarch) == native_target():
                with tempfile.TemporaryDirectory() as tmp:
                    binary = Path(tmp) / "aibox"
                    binary.write_bytes(tar.extractfile(f"{top}/bin/aibox").read())
                    binary.chmod(0o755)
                    printed = run([binary, "version"], cwd=tmp).stdout.strip()
                    if printed != version:
                        raise Refused(f"aibox version prints {printed}, expected {version}")
        sbom = read_json(assets / f"{top}.spdx.json")
        if sbom["packages"][0]["checksums"][0]["checksumValue"] != sums[name]:
            raise Refused(f"the SBOM of {name} names another digest")
    bundle = oci.Bundle(directory / "oci")
    bundle.verify()
    expected = expected_repositories()
    if set(bundle.tags) != expected:
        raise Refused(f"the OCI bundle is not complete: {sorted(set(bundle.tags) ^ expected)}")
    subjects = {(s["name"], s["digest"]["sha256"]) for s in read_json(assets / f"aibox-v{version}.provenance.json")["subject"]}
    want = {(f"{REGISTRY}/{r}:{t}", d[7:]) for r, tags in bundle.tags.items() for t, d in tags.items()}
    want |= {(n, d) for n, d in sums.items() if not n.endswith(".provenance.json")}
    if subjects != want:
        raise Refused("the provenance does not name exactly the assets and the OCI artifacts")
    return bundle


def build(version, directory):
    source = preflight(version)
    if directory.exists():
        raise Refused(f"{directory} exists: inspect it, and remove it only if that candidate is no longer needed")
    assets = directory / "assets"
    assets.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="aibox-release-") as tmp:
        work = Path(tmp)
        host, feature_bin = build_executables(version, work)
        check_pins(feature_bin)
        write_archives(version, host, assets, source["epoch"])
        bundle = build_bundle(directory / "oci", feature_bin, work)
        mods = notices.modules()
        write_sboms(version, assets, host, feature_bin, bundle, mods, source["epoch"])
        shutil.copyfile(ROOT / "scripts/install-v1.sh", assets / INSTALLER)
        for name in ("LICENSE", "THIRD-PARTY-NOTICES.md"):
            shutil.copyfile(ROOT / name, assets / name)
        write_provenance(version, assets, bundle, source, mods)
        write_checksums(assets)
    binaries = [x for o, a in TARGETS for x in ("--binary", f"{o}/{a}={assets / archive_name(version, o, a)}")]
    candidate = directory / f"candidate-v{version}.json"
    run([ROOT / "scripts/docs-matrix", "candidate", "record", "--version", f"v{version}", *binaries,
         "--targets", ",".join(f"{o}/{a}" for o, a in TARGETS), "--output", candidate])
    verify(version, directory)
    record = Record.create(directory, {
        "schema": "aibox.release-record/v1", "version": version, "tag": f"v{version}", "prerelease": is_prerelease(version),
        "source": {"commit": source["commit"], "tree": source["tree"], "branch": git("rev-parse", "--abbrev-ref", "HEAD")},
        "tools": {"go": GO_TOOLCHAIN, "node": run(["node", "--version"]).stdout.strip(), "devcontainerCli": "0.89.0"},
        "sha256sums": sha256_file(assets / "SHA256SUMS"), "candidateRecord": candidate.name,
        "ociArtifacts": {f"{r}:{t}": d for r, tags in sorted(bundle.tags.items()) for t, d in sorted(tags.items())}})
    record.step("build", "passed", repositories=len(bundle.tags))
    return directory
