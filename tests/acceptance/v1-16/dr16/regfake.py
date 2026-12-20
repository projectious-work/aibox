"""The registry fake of the online journeys: an HTTPS server with a test certificate authority that records every request.

States per repository path (doctor@v3 testSeams.realize.registry): same (answers the lock digest), changed (another digest),
auth_required (401), unreachable (the connection is closed without an answer), redirect (to another host), slow, large.
The token states follow doctor@v3 DR-S5 (one anonymous token for each reference): token_same and token_changed answer 401 with a Bearer
challenge whose realm is /token on the same host, give a token of their own for the scope repository:<path>:pull and answer the manifest
only for that token; foreign_realm (realm on another host), http_realm (realm over http), second_401 (the token is refused again),
token_huge and token_endless (the token answer is over its bound), garbage (the manifest answer is not a manifest), redirect_userinfo
(a redirect to an address with a user name). The body of a manifest is a manifest of schemaVersion 2."""
from __future__ import annotations

import hashlib
import http.server
import json
import os
import socket
import ssl
import subprocess
import threading
import time


def make_pki(d: str, openssl: str) -> tuple[str, str, str]:
    """(ca.pem, server.pem, server.key) for 127.0.0.1 and localhost."""
    def sh(*a):
        subprocess.run([openssl, *a], cwd=d, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    sh("ecparam", "-genkey", "-name", "prime256v1", "-noout", "-out", "ca.key")
    sh("req", "-x509", "-new", "-key", "ca.key", "-subj", "/CN=aibox-test-ca", "-days", "2", "-out", "ca.pem",
       "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    sh("ecparam", "-genkey", "-name", "prime256v1", "-noout", "-out", "server.key")
    sh("req", "-new", "-key", "server.key", "-subj", "/CN=localhost", "-out", "server.csr")
    with open(os.path.join(d, "ext.cnf"), "w") as fh:
        fh.write("subjectAltName=IP:127.0.0.1,DNS:localhost\nbasicConstraints=CA:FALSE\nextendedKeyUsage=serverAuth\n")
    sh("x509", "-req", "-in", "server.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial", "-days", "2", "-out", "server.pem", "-extfile", "ext.cnf")
    return os.path.join(d, "ca.pem"), os.path.join(d, "server.pem"), os.path.join(d, "server.key")


TOKEN_STATES = ("token_same", "token_changed", "token_huge", "token_endless", "foreign_realm", "http_realm", "second_401")


class Registry:
    def __init__(self, pki, states: dict, digests: dict):
        """states: repository path -> state; digests: repository path -> the lock digest ('sha256:...')."""
        self.states, self.digests, self.requests, self.lock = states, digests, [], threading.Lock()
        reg = self

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            def log_message(self, *a): pass
            def token_of(self, path):
                return "tok-" + hashlib.sha256(path.encode()).hexdigest()[:24]

            def do_GET(self):
                with reg.lock:
                    reg.requests.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "t": time.time()})
                if self.path.startswith("/token"):
                    return self.token()
                path = self.path.split("/manifests/")[0].removeprefix("/v2/")
                st = reg.states.get(path, "same")
                if st == "unreachable":
                    self.connection.close(); return
                if st == "auth_required":
                    self.send_response(401); self.send_header("Content-Length", "0"); self.end_headers(); return
                if st == "redirect":
                    self.send_response(302); self.send_header("Location", "https://other.invalid/x"); self.send_header("Content-Length", "0"); self.end_headers(); return
                if st == "redirect_userinfo":
                    self.send_response(302); self.send_header("Location", f"https://user:pw@{reg.host}/v2/{path}/manifests/x"); self.send_header("Content-Length", "0"); self.end_headers(); return
                if st in TOKEN_STATES:
                    want = "Bearer " + self.token_of(path)
                    if self.headers.get("Authorization") != want or st == "second_401":
                        realm = {"foreign_realm": "https://other.invalid/token", "http_realm": f"http://{reg.host}/token"}.get(st, f"https://{reg.host}/token")
                        self.send_response(401)
                        self.send_header("WWW-Authenticate", f'Bearer realm="{realm}",service="registry.test",scope="repository:{path}:pull"')
                        self.send_header("Content-Length", "0"); self.end_headers(); return
                if st == "slow":
                    time.sleep(8)
                if st == "slow4":
                    time.sleep(4)
                if st == "garbage":
                    body = b"<html>not a manifest</html>"
                elif st == "large":
                    body = b"x" * (1 << 20)
                else:
                    body = b'{"schemaVersion":2,"mediaType":"application/vnd.oci.image.manifest.v1+json","config":{},"layers":[]}'
                dg = reg.digests.get(path, "sha256:" + "0" * 64)
                asked = self.path.split("/manifests/")[-1]
                if asked.startswith("sha256:"):
                    dg = asked  # a registry answers a request by digest with that digest (an unchanged digest-pinned reference)
                if st in ("changed", "token_changed"):
                    dg = "sha256:" + "d" * 64
                self.send_response(200)
                self.send_header("Docker-Content-Digest", dg)
                self.send_header("Content-Type", "application/vnd.oci.image.manifest.v1+json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except OSError:
                    pass

            def token(self):
                scope = ""
                for part in self.path.partition("?")[2].split("&"):
                    if part.startswith("scope="):
                        scope = part[6:].replace("%3A", ":").replace("%2F", "/")
                path = scope.removeprefix("repository:").removesuffix(":pull")
                st = reg.states.get(path, "same")
                if st == "token_endless":
                    self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
                    try:
                        self.wfile.write(b'{"token":"')
                        for _ in range(100000):
                            self.wfile.write(b"x" * 4096)
                    except OSError:
                        pass
                    self.close_connection = True
                    return
                tok = ("t" * 40000) if st == "token_huge" else self.token_of(path)
                body = json.dumps({"token": tok, "expires_in": 60}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        ca, crt, key = pki
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(crt, key)
        self.srv.socket = ctx.wrap_socket(self.srv.socket, server_side=True)
        self.srv.daemon_threads = True
        self.port = self.srv.server_address[1]
        self.host = f"127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        self.srv.shutdown()
        self.srv.server_close()
