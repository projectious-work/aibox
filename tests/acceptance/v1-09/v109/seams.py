"""The test seams the suite needs from the binary, in one place.

The frozen specification names several seams without defining them ("the fixture store (test seam)",
"an environment that makes two names collide (test seam)", "a file-access recorder", "a socket recorder",
"the generator"). A black-box suite cannot invent the product's side of them, so the suite PROPOSES the
contract below. The implementation track either provides exactly this or changes this file (and
READINGS.md, R-SEAM) in the same commit. The product provides them only under the Go build tag `aibox_testseams`. A journey that needs a seam the binary does not provide fails
with the seam's name; it is never skipped and never weakened.

Environment variables are passed only to the process under test, never to a CLI call of another journey.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from . import contract as C


@dataclass(frozen=True)
class Seam:
    name: str
    env: dict          # environment members the binary reads
    what: str          # the behaviour the suite expects


FIXTURE_STORE_DIR = str(C.FIX / "store")
FIXTURE_PRODUCT_VERSION = "1.0.0-fixture"


def knowledge_fixture_store(path: str | None = None) -> Seam:
    """`mcp serve` (any context) serves the store generated in memory from <dir>/source.json (the layout of
    fixtures/store: docs-site/, templates/, schemas/) instead of the embedded one, with product version 1.0.0-fixture."""
    return Seam("knowledge-fixture-store",
                {"AIBOX_TEST_KNOWLEDGE_STORE": path or FIXTURE_STORE_DIR, "AIBOX_TEST_PRODUCT_VERSION": FIXTURE_PRODUCT_VERSION},
                "serve the fixture store with product version 1.0.0-fixture")


def registry_collision(kind: str = "tool") -> Seam:
    """The registry of the started context holds two tools (or two resources, kind `resource`) with one name."""
    return Seam("registry-collision", {"AIBOX_TEST_REGISTRY_COLLISION": kind},
                "start fails with exit 5 and a bootstrap diagnostic")


def file_access_recorder(log_path: str) -> Seam:
    """The knowledge reads append one line per file the process opens (path, flags) to log_path."""
    return Seam("file-access-recorder", {"AIBOX_TEST_FILE_ACCESS_LOG": log_path},
                "record every open(2) of a path outside the embedded store")


def socket_recorder(log_path: str) -> Seam:
    """Every socket(2)/listen/connect the process makes is appended to log_path (none are expected)."""
    return Seam("socket-recorder", {"AIBOX_TEST_SOCKET_LOG": log_path}, "record network sockets")


# terminal-workspace@v1 (J-OI-37, R-V2-TW1): "the build tag twtest reads the marker root from a directory given by the test"
# (interfaces.json delivery.feature.marker.testSeam) does not say HOW the test gives it. The suite proposes this name, in the same
# style as the other seams; the binary of --aibox-seams must then be built with both tags (`aibox_testseams twtest`).
TW_BUILD_TAG = "twtest"


def tw_marker_root(path: str) -> Seam:
    """The directory that replaces /usr/local/share/aibox: <path>/terminal/feature.json is the marker of the Feature workspace/terminal."""
    return Seam("tw-marker-root", {"AIBOX_TEST_TW_MARKER_ROOT": path}, "read the Feature marker below this directory instead of /usr/local/share/aibox")


def env_of(*seams: Seam) -> dict:
    out: dict = {}
    for s in seams:
        out.update(s.env)
    return out


# The generator and its verification run through `go run` so that the gate image needs no extra binary.
# {SOURCE} is a store source file, {OUT} an output directory, {ROOT} the directory the source paths are relative to.
GENERATOR_ARGV = ["go", "run", "-tags", "aibox_testseams", "./internal/knowledge/cmd/storegen"]
GENERATOR_FLAGS = {"generate": ["--source", "{SOURCE}", "--root", "{ROOT}", "--out", "{OUT}", "--product-version", FIXTURE_PRODUCT_VERSION],
                   "verify": ["--source", "{SOURCE}", "--root", "{ROOT}", "--check", "{OUT}", "--product-version", FIXTURE_PRODUCT_VERSION]}
GENERATOR_FAILURE_PREFIX = "storegen: failed: "     # followed by the drift reason, e.g. `storegen: failed: sourceDigest`


def generator_command(mode: str, source: str, root: str, out: str) -> list[str]:
    flags = [f.replace("{SOURCE}", source).replace("{ROOT}", root).replace("{OUT}", out) for f in GENERATOR_FLAGS[mode]]
    return GENERATOR_ARGV + flags



# --- knowledge store generator: layout of the output directory (proposed with the seam above) -------------
# guide-index.json, template-index.json, guide-<id>.md (the body), schema-<id>.json (the verbatim copy),
# schema-<id>.meta.json, template-<id>/<path> (each template file). The names of the first three groups equal
# fixtures/store/golden. The real store: a source file at REAL_SOURCE (paths relative to the repository root)
# and the committed generated files in REAL_COMMITTED, verified by the `verify` mode.
REAL_SOURCE = "internal/knowledge/store.source.json"
REAL_COMMITTED = "internal/knowledge/generated"
# File-access recorder format: one line per open, `<flags>\t<absolute path>`.


# The seams exist only in a binary built with `-tags aibox_testseams` (--aibox-seams). The shipped binary (--aibox) has none.
BUILD_TAG = "aibox_testseams"
ALL_ENV_NAMES = ["AIBOX_TEST_KNOWLEDGE_STORE", "AIBOX_TEST_PRODUCT_VERSION", "AIBOX_TEST_REGISTRY_COLLISION",
                 "AIBOX_TEST_FILE_ACCESS_LOG", "AIBOX_TEST_SOCKET_LOG", "AIBOX_TEST_TW_MARKER_ROOT"]


def needs_seam_binary(env: dict | None) -> list[str]:
    """The AIBOX_TEST_* names in an environment: a step that sets one runs on the seam binary."""
    return sorted(k for k in (env or {}) if k in ALL_ENV_NAMES)
