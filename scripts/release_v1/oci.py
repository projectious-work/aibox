"""OCI bundle and client: a loopback registry that keeps what it receives, and a byte-for-byte copy to another registry.

The bundle is a directory with `blobs/sha256/<hex>` (blobs and manifests), `media.json` (media type of every manifest) and
`tags.json` ({repository: {tag: digest}}). The pinned Dev Container CLI publishes into the loopback registry with the final
names, so the bundle holds the exact manifests that the publication copies."""
from __future__ import annotations

import base64
import hashlib
import http.server
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .core import Refused, read_json, sha256, write_json

ACCEPT = "application/vnd.oci.image.manifest.v1+json, application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.v2+json, application/vnd.docker.distribution.manifest.list.v2+json"
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")


def normal_tar(data):
    out = io.BytesIO()
    with tarfile.open(fileobj=io.BytesIO(data)) as old, tarfile.open(fileobj=out, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for member in sorted(old.getmembers(), key=lambda m: m.name):
            if not (member.isfile() or member.isdir()):
                raise Refused(f"unexpected entry {member.name} in a package")
            info = tarfile.TarInfo(member.name)
            info.type, info.size = member.type, member.size
            info.mode = 0o755 if member.isdir() or member.mode & 0o100 else 0o644
            tar.addfile(info, old.extractfile(member) if member.isfile() else None)
    return out.getvalue()


class Bundle:
    def __init__(self, directory):
        self.dir = Path(directory)
        self.blobs = self.dir / "blobs" / "sha256"
        self.blobs.mkdir(parents=True, exist_ok=True)
        self.tags = read_json(self.dir / "tags.json") if (self.dir / "tags.json").is_file() else {}
        self.media = read_json(self.dir / "media.json") if (self.dir / "media.json").is_file() else {}
        self.lock = threading.Lock()

    def path(self, digest):
        if not DIGEST_RE.match(digest):
            raise Refused(f"not a digest: {digest!r}")
        return self.blobs / digest[7:]

    def put(self, data):
        digest = "sha256:" + sha256(data)
        self.path(digest).write_bytes(data)
        return digest

    def get(self, digest):
        """The bytes of a digest, checked against it."""
        try:
            data = self.path(digest).read_bytes()
        except OSError as exc:
            raise Refused(f"the bundle does not hold {digest}") from exc
        if "sha256:" + sha256(data) != digest:
            raise Refused(f"the bundle is damaged: {digest}")
        return data

    def put_manifest(self, repository, reference, media, data):
        with self.lock:
            digest = self.put(data)
            self.media[digest] = media
            if not DIGEST_RE.match(reference):
                self.tags.setdefault(repository, {})[reference] = digest
            elif reference != digest:
                raise Refused(f"manifest digest mismatch for {repository}")
            return digest

    def save(self):
        write_json(self.dir / "tags.json", self.tags)
        write_json(self.dir / "media.json", self.media)

    def children(self, digest):
        """(manifests, blobs) that a manifest names."""
        doc = json.loads(self.get(digest))
        if "manifests" in doc:
            return [m["digest"] for m in doc["manifests"]], []
        return [], [d["digest"] for d in [doc["config"], *doc["layers"]]]

    def normalise(self):
        """Rewrites the tar layers of the Dev Container CLI without times, owners and directory order, and drops what is no longer named.

        The CLI packs a fresh copy, so its layers hold the time of the build. An unchanged Feature must keep its digest from one
        release to the next, or its immutable version could not be published again."""
        new = {}
        for digest in {d for tags in self.tags.values() for d in tags.values()}:
            doc = json.loads(self.get(digest))
            layers = [la for la in doc.get("layers", []) if la["mediaType"] == "application/vnd.devcontainers.layer.v1+tar"]
            for layer in layers:
                data = normal_tar(self.get(layer["digest"]))
                layer["digest"], layer["size"] = self.put(data), len(data)
            new[digest] = self.put(json.dumps(doc, separators=(",", ":"), ensure_ascii=False).encode()) if layers else digest
            self.media[new[digest]] = self.media[digest]
        self.tags = {r: {t: new[d] for t, d in tags.items()} for r, tags in self.tags.items()}
        named = set(new.values())
        for digest in list(named):
            manifests, blobs = self.children(digest)
            named.update(manifests, blobs, *(self.children(m)[1] for m in manifests))
        for path in self.blobs.iterdir():
            if "sha256:" + path.name not in named:
                path.unlink()
        self.media = {d: m for d, m in self.media.items() if d in named}
        self.save()

    def verify(self):
        """Every tag resolves to intact content; returns the number of repositories."""
        for tags in self.tags.values():
            for digest in set(tags.values()):
                manifests, blobs = self.children(digest)
                for m in manifests:
                    blobs += self.children(m)[1]
                for b in blobs:
                    self.get(b)
        return len(self.tags)


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def reply(self, status, body=b"", **headers):
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def body(self):
        if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
            data = b""
            while True:
                size = int(self.rfile.readline().split(b";")[0], 16)
                data += self.rfile.read(size)
                self.rfile.readline()
                if size == 0:
                    return data
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def handle_any(self):
        bundle, data = self.server.bundle, self.body()
        url = urllib.parse.urlsplit(self.path)
        query = urllib.parse.parse_qs(url.query)
        if url.path in ("/v2", "/v2/"):
            return self.reply(200, b"{}", Content_Type="application/json")
        m = re.match(r"^/v2/([a-z0-9._/-]+)/(manifests|blobs|tags)/(.*)$", url.path)
        if not m:
            return self.reply(404)
        repository, kind, reference = m.groups()
        read = self.command in ("GET", "HEAD")
        if kind == "tags":
            if repository not in bundle.tags:
                return self.reply(404)
            return self.reply(200, json.dumps({"name": repository, "tags": sorted(bundle.tags[repository])}).encode(), Content_Type="application/json")
        if kind == "manifests" and self.command == "PUT":
            digest = bundle.put_manifest(repository, reference, self.headers["Content-Type"], data)
            return self.reply(201, Docker_Content_Digest=digest, Location=f"/v2/{repository}/manifests/{digest}")
        if kind == "manifests" and read:
            digest = reference if DIGEST_RE.match(reference) else bundle.tags.get(repository, {}).get(reference)
            if digest not in bundle.media:
                return self.reply(404)
            return self.reply(200, bundle.get(digest), Content_Type=bundle.media[digest], Docker_Content_Digest=digest)
        if kind == "blobs" and read:
            if not DIGEST_RE.match(reference) or not bundle.path(reference).is_file():
                return self.reply(404)
            return self.reply(200, bundle.get(reference), Content_Type="application/octet-stream", Docker_Content_Digest=reference)
        if kind == "blobs" and self.command == "POST":
            return self.reply(202, Location=f"/v2/{repository}/blobs/uploads/session", Range="0-0")
        if kind == "blobs" and self.command == "PUT" and "digest" in query:
            if "sha256:" + sha256(data) != query["digest"][0]:
                return self.reply(400)
            return self.reply(201, Docker_Content_Digest=bundle.put(data), Location=f"/v2/{repository}/blobs/{query['digest'][0]}")
        return self.reply(405)

    do_GET = do_HEAD = do_PUT = do_POST = do_PATCH = handle_any


class LoopbackRegistry:
    """`with LoopbackRegistry(bundle) as host:` serves the bundle on localhost and saves its tags at the end."""

    def __init__(self, bundle, port=0):
        self.bundle = bundle
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", port), _Handler)
        self.server.bundle = bundle

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return f"localhost:{self.server.server_address[1]}"

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
        self.bundle.save()


def docker_credentials(host):
    """(user, secret) of `docker login` for the host, or None. Nothing is printed or stored."""
    config = Path(os.environ.get("DOCKER_CONFIG") or Path.home() / ".docker") / "config.json"
    if not config.is_file():
        return None
    doc = read_json(config)
    auth = (doc.get("auths") or {}).get(host, {}).get("auth")
    if auth:
        user, _, secret = base64.b64decode(auth).decode().partition(":")
        return user, secret
    helper = (doc.get("credHelpers") or {}).get(host) or doc.get("credsStore")
    if helper and shutil.which(f"docker-credential-{helper}"):
        cp = subprocess.run([f"docker-credential-{helper}", "get"], input=host, capture_output=True, text=True, check=False)
        if cp.returncode == 0:
            got = json.loads(cp.stdout)
            return got["Username"], got["Secret"]
    return None


class Client:
    """The parts of the distribution protocol that the publication needs. Plain HTTP only for localhost."""

    def __init__(self, host, credentials=None):
        self.host = host
        self.base = ("http://" if host.split(":")[0] == "localhost" else "https://") + host
        self.credentials = credentials
        self.tokens = {}

    def _token(self, repository, challenge, write):
        fields = dict(re.findall(r'(\w+)="([^"]*)"', challenge))
        realm = urllib.parse.urlsplit(fields.get("realm", ""))
        # The credentials go to the registry's own host only.
        if realm.scheme != "https" or realm.hostname != self.host.split(":")[0]:
            raise Refused(f"{self.host} names an unexpected token service: {fields.get('realm')}")
        query = urllib.parse.urlencode({"service": fields.get("service", ""), "scope": f"repository:{repository}:{'pull,push' if write else 'pull'}"})
        req = urllib.request.Request(f"{fields['realm']}?{query}")
        if self.credentials:
            req.add_header("Authorization", "Basic " + base64.b64encode(":".join(self.credentials).encode()).decode())
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                doc = json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                return None
            raise Refused(f"the token service of {self.host} answers {exc.code}") from exc
        return doc.get("token") or doc.get("access_token")

    def request(self, method, repository, path, data=None, headers=None, write=False, absolute=None):
        url = absolute or f"{self.base}/v2/{repository}/{path}"
        key = (repository, write)
        for attempt in (1, 2):
            req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
            if self.tokens.get(key):
                # Unredirected: a blob redirect to a storage host never receives the registry token.
                req.add_unredirected_header("Authorization", "Bearer " + self.tokens[key])
            try:
                with urllib.request.urlopen(req, timeout=300) as resp:
                    return resp.status, resp.headers, resp.read()
            except urllib.error.HTTPError as exc:
                challenge = exc.headers.get("WWW-Authenticate", "")
                if exc.code == 401 and attempt == 1 and challenge.lower().startswith("bearer"):
                    self.tokens[key] = self._token(repository, challenge, write)
                    if self.tokens[key]:
                        continue
                return exc.code, exc.headers, exc.read()
            except urllib.error.URLError as exc:
                raise Refused(f"{method} {self.host}/{repository}: {exc.reason}") from exc
        raise AssertionError("unreachable")

    def digest_of(self, repository, reference, write=False):
        """Digest of a tag or None when the registry has none (or hides it: 401, 403 and 404 look alike)."""
        status, _, body = self.request("GET", repository, f"manifests/{reference}", headers={"Accept": ACCEPT}, write=write)
        if status == 200:
            return "sha256:" + hashlib.sha256(body).hexdigest()
        if status in (401, 403, 404):
            return None
        raise Refused(f"{self.host}/{repository}:{reference}: HTTP {status}")

    def may_push(self, repository):
        """Asks for an upload and sends nothing: (allowed, answer of the registry). The registry forgets an unused upload."""
        status, _, body = self.request("POST", repository, "blobs/uploads/", data=b"", write=True)
        return status == 202, f"HTTP {status} {body[:200].decode(errors='replace').strip()}"

    def push_blob(self, repository, bundle, digest):
        if self.request("HEAD", repository, f"blobs/{digest}", write=True)[0] == 200:
            return
        status, headers, body = self.request("POST", repository, "blobs/uploads/", data=b"", write=True)
        if status != 202:
            raise Refused(f"{self.host}/{repository} refuses an upload: HTTP {status} {body[:200]!r}")
        location = urllib.parse.urljoin(f"{self.base}/v2/{repository}/blobs/uploads/", headers["Location"])
        if urllib.parse.urlsplit(location).netloc != urllib.parse.urlsplit(self.base).netloc:
            raise Refused(f"{self.host} sends uploads to another host: {location}")
        url = location + ("&" if "?" in location else "?") + urllib.parse.urlencode({"digest": digest})
        status, _, body = self.request("PUT", repository, "", data=bundle.get(digest), headers={"Content-Type": "application/octet-stream"}, write=True, absolute=url)
        if status not in (201, 202):
            raise Refused(f"{self.host}/{repository}: blob {digest}: HTTP {status} {body[:200]!r}")

    def push_manifest(self, repository, bundle, digest, reference):
        status, _, body = self.request("PUT", repository, f"manifests/{reference}", data=bundle.get(digest),
                                       headers={"Content-Type": bundle.media[digest]}, write=True)
        if status not in (200, 201):
            raise Refused(f"{self.host}/{repository}:{reference}: HTTP {status} {body[:200]!r}")


# A full version is immutable. The Dev Container CLI also writes the moving tags MAJOR, MAJOR.MINOR and latest.
IMMUTABLE_TAG = re.compile(r"^\d+\.\d+\.\d+")


def each(work, items):
    """Runs work for every item, a few at a time, and returns the results in order. The first refusal is raised."""
    with ThreadPoolExecutor(max_workers=6) as pool:
        return list(pool.map(work, items))


def plan(client, bundle):
    """[(repository, tag, digest, state)] with state new, same, move or conflict."""
    def one(item):
        repository, tags = item
        rows = []
        for tag, digest in sorted(tags.items()):
            there = client.digest_of(repository, tag, write=bool(client.credentials))
            state = "new" if there is None else "same" if there == digest else "conflict" if IMMUTABLE_TAG.match(tag) else "move"
            rows.append((repository, tag, digest, state))
        return rows
    return [row for rows in each(one, sorted(bundle.tags.items())) for row in rows]


def publish(client, bundle, rows, log=print):
    """Copies the planned rows, repository by repository: blobs, manifests, the full version, and the moving tags last."""
    conflicts = [f"{r}:{t}" for r, t, _, s in rows if s == "conflict"]
    if conflicts:
        raise Refused("published versions are immutable and differ from the candidate: " + ", ".join(conflicts)
                      + ". Raise the version of these artifacts and build a new candidate.")
    todo = {}
    for row in rows:
        if row[3] != "same":
            todo.setdefault(row[0], []).append(row)

    def one(own):
        for repository, tag, digest, state in sorted(own, key=lambda r: not IMMUTABLE_TAG.match(r[1])):
            manifests, blobs = bundle.children(digest)
            for m in manifests:
                for b in bundle.children(m)[1]:
                    client.push_blob(repository, bundle, b)
                client.push_manifest(repository, bundle, m, m)
            for b in blobs:
                client.push_blob(repository, bundle, b)
            client.push_manifest(repository, bundle, digest, tag)
            if client.digest_of(repository, tag, write=True) != digest:
                raise Refused(f"{client.host}/{repository}:{tag} does not return the digest that was pushed")
            log(f"{state:5} {client.host}/{repository}:{tag} {digest}")
        return len(own)
    return sum(each(one, todo.values()))


def verify_published(client, bundle):
    """Reads every full version back without credentials, content included. Returns the repositories that fail, with the reason."""
    def one(item):
        repository, tags = item
        for tag, digest in sorted(tags.items()):
            there = client.digest_of(repository, tag)
            if there != digest:
                return "not readable without a login (private or missing)" if there is None else f"{tag} is {there}, expected {digest}"
        for digest in set(tags.values()):
            manifests, blobs = bundle.children(digest)
            for m in manifests:
                blobs += bundle.children(m)[1]
            for b in blobs:
                status, _, body = client.request("GET", repository, f"blobs/{b}")
                if status != 200 or "sha256:" + sha256(body) != b:
                    return f"blob {b}: HTTP {status} or other content"
        return None
    items = sorted(bundle.tags.items())
    return {repository: reason for (repository, _), reason in zip(items, each(one, items)) if reason}
