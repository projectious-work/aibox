#!/usr/bin/env python3
"""Build and push the preview sidecar image without a container engine (workspace-preview@v2 previewSite.image.test, PV-007).

The gate image holds no container engine (a nested one is refused by the host), so the gate builds the image itself. The
Containerfile stays the source of truth: this script reads it, accepts only the instructions of a `FROM scratch` image
(`COPY --chmod=MODE <name> <dest>`, `USER`, `EXPOSE`, `ENTRYPOINT [..]`) and refuses any other (a `RUN` cannot be built here).
The result is an OCI image index of one manifest per architecture (linux/amd64 and linux/arm64), each with one uncompressed
layer. Every timestamp is SOURCE_DATE_EPOCH (required; the gate sets 0), every JSON document is canonical (sorted keys,
no blanks), the tar has no user or group names and sorted members, so two builds of one executable give one digest and no
compressor version enters it.

Usage:
  preview-image.py build  --containerfile F --bin-dir D --out DIR   (D holds aibox-pdf-server-linux-<arch>; prints the index digest)
  preview-image.py push   --layout DIR --registry HOST:PORT --repo NAME   (prints the digest that the registry reports)
"""
import argparse
import datetime
import hashlib
import io
import json
import os
import pathlib
import re
import shlex
import sys
import tarfile
import urllib.error
import urllib.request

ARCHES = ("amd64", "arm64")
OCI_MANIFEST = "application/vnd.oci.image.manifest.v1+json"
OCI_INDEX = "application/vnd.oci.image.index.v1+json"
OCI_CONFIG = "application/vnd.oci.image.config.v1+json"
OCI_LAYER = "application/vnd.oci.image.layer.v1.tar"


def canon(doc):
    return json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()


def digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def parse_containerfile(path):
    spec = {"copy": None, "user": None, "expose": [], "entrypoint": None}
    seen_from = False
    for raw in pathlib.Path(path).read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        word, _, rest = line.partition(" ")
        word = word.upper()
        if not seen_from:
            if word != "FROM" or rest.strip() != "scratch":
                sys.exit("Containerfile: the first instruction must be `FROM scratch`")
            seen_from = True
        elif word == "COPY":
            m = re.fullmatch(r"--chmod=([0-7]{3,4}) (\S+) (/\S+)", rest.strip())
            if not m or spec["copy"]:
                sys.exit("Containerfile: exactly one `COPY --chmod=MODE <name> </dest>` is supported")
            spec["copy"] = (int(m.group(1), 8), m.group(2), m.group(3))
        elif word == "USER":
            spec["user"] = rest.strip()
        elif word == "EXPOSE":
            spec["expose"] += [p if "/" in p else p + "/tcp" for p in rest.split()]
        elif word == "ENTRYPOINT":
            spec["entrypoint"] = json.loads(rest)
        else:
            sys.exit(f"Containerfile: instruction {word} is not supported by the engine-less build (only FROM scratch, COPY, USER, EXPOSE, ENTRYPOINT)")
    if not seen_from or not spec["copy"] or not spec["entrypoint"]:
        sys.exit("Containerfile: FROM scratch, one COPY and an ENTRYPOINT are required")
    return spec


def layer_tar(content, mode, dest, epoch):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        parts = dest.strip("/").split("/")
        for i in range(1, len(parts)):
            info = tarfile.TarInfo("/".join(parts[:i]) + "/")
            info.type, info.mode, info.mtime = tarfile.DIRTYPE, 0o755, epoch
            tar.addfile(info)
        info = tarfile.TarInfo("/".join(parts))
        info.size, info.mode, info.mtime = len(content), mode, epoch
        tar.addfile(info, io.BytesIO(content))
    return buf.getvalue()


def build(args):
    if "SOURCE_DATE_EPOCH" not in os.environ:
        sys.exit("SOURCE_DATE_EPOCH must be set (the gate sets 0)")
    epoch = int(os.environ["SOURCE_DATE_EPOCH"])
    created = "1970-01-01T00:00:00Z" if epoch == 0 else datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    spec = parse_containerfile(args.containerfile)
    mode, _name, dest = spec["copy"]
    out = pathlib.Path(args.out)
    blobs = out / "blobs" / "sha256"
    blobs.mkdir(parents=True)

    def put(data):
        d = digest(data)
        (blobs / d.split(":")[1]).write_bytes(data)
        return {"digest": d, "size": len(data)}

    manifests = []
    for arch in ARCHES:
        content = (pathlib.Path(args.bin_dir) / f"aibox-pdf-server-linux-{arch}").read_bytes()
        tar_bytes = layer_tar(content, mode, dest, epoch)
        layer = put(tar_bytes)
        config = {"architecture": arch, "os": "linux", "created": created,
                  "config": {"User": spec["user"] or "", "ExposedPorts": {p: {} for p in spec["expose"]}, "Entrypoint": spec["entrypoint"]},
                  "rootfs": {"type": "layers", "diff_ids": [layer["digest"]]},
                  "history": [{"created": created, "created_by": f"COPY --chmod={mode:04o} aibox-pdf-server {dest}"}]}
        cfg = put(canon(config))
        manifest = {"schemaVersion": 2, "mediaType": OCI_MANIFEST,
                    "config": {"mediaType": OCI_CONFIG, **cfg}, "layers": [{"mediaType": OCI_LAYER, **layer}]}
        m = put(canon(manifest))
        manifests.append({"mediaType": OCI_MANIFEST, **m, "platform": {"architecture": arch, "os": "linux"}})
    index = canon({"schemaVersion": 2, "mediaType": OCI_INDEX, "manifests": manifests})
    top = put(index)
    (out / "oci-layout").write_text('{"imageLayoutVersion":"1.0.0"}\n')
    (out / "index.digest").write_text(top["digest"] + "\n")
    print(top["digest"])


def request(method, url, data=None, headers=None):
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        return urllib.request.urlopen(req, timeout=60)
    except urllib.error.HTTPError as err:
        sys.exit(f"{method} {url}: HTTP {err.code} {err.read()[:200]!r}")


def push(args):
    layout = pathlib.Path(args.layout)
    top = (layout / "index.digest").read_text().strip()
    base = f"http://{args.registry}/v2/{args.repo}"
    blob_dir = layout / "blobs" / "sha256"
    index = json.loads((blob_dir / top.split(":")[1]).read_bytes())
    pushed = []

    def push_blob(d):
        data = (blob_dir / d.split(":")[1]).read_bytes()
        head = urllib.request.Request(f"{base}/blobs/{d}", method="HEAD")
        try:
            urllib.request.urlopen(head, timeout=60).close()
            return
        except urllib.error.HTTPError:
            pass
        resp = request("POST", f"{base}/blobs/uploads/", b"", {"Content-Length": "0"})
        location = resp.headers["Location"]
        resp.close()
        if location.startswith("/"):
            location = f"http://{args.registry}{location}"
        request("PUT", location + ("&" if "?" in location else "?") + "digest=" + d, data, {"Content-Type": "application/octet-stream"}).close()
        pushed.append(d)

    def push_manifest(d, media):
        data = (blob_dir / d.split(":")[1]).read_bytes()
        request("PUT", f"{base}/manifests/{d}", data, {"Content-Type": media}).close()

    for entry in index["manifests"]:
        manifest = json.loads((blob_dir / entry["digest"].split(":")[1]).read_bytes())
        push_blob(manifest["config"]["digest"])
        for layer in manifest["layers"]:
            push_blob(layer["digest"])
        push_manifest(entry["digest"], entry["mediaType"])
    push_manifest(top, OCI_INDEX)
    # What the registry reports, read back: the pins file is checked against this and not against the local computation.
    resp = request("GET", f"{base}/manifests/{top}", headers={"Accept": OCI_INDEX})
    body, reported = resp.read(), resp.headers["Docker-Content-Digest"]
    if digest(body) != top or reported != top:
        sys.exit(f"the registry returns {reported} (body {digest(body)}) for the pushed {top}")
    print(reported)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    for flag in ("--containerfile", "--bin-dir", "--out"):
        b.add_argument(flag, required=True)
    p = sub.add_parser("push")
    for flag in ("--layout", "--registry", "--repo"):
        p.add_argument(flag, required=True)
    args = ap.parse_args()
    build(args) if args.cmd == "build" else push(args)


if __name__ == "__main__":
    main()
