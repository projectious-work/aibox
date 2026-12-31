# V1-23: Release flow

First part of roadmap phase V1-23: the local flow that builds, rehearses and publishes a v1 release. The publication itself is not part of this note. Procedure: [`docs/engineering/v1-release-process.md`](../engineering/v1-release-process.md).

## 2026-12-30 What exists

| Requirement | Code | Proof |
|---|---|---|
| Executables for linux and darwin, amd64 and arm64; checksums; licences in the archives | `scripts/release_v1/build.py`, `notices.py` | `build` ends with `verify`; two builds of one commit gave the same `SHA256SUMS` |
| SBOM (`SSC-014`), provenance (`SSC-013`) | `build.py` `write_sboms`, `write_provenance` | `verify` compares digests and subjects |
| Features, Templates, preview image | `build.py` `build_bundle`, `oci.py` | `rehearse`; two Features installed from the copied packages in a real container, the preview image started |
| F09: install, check, update, uninstall, completion | `scripts/install-v1.sh`, `build.py` `completions` | `rehearse`, `scripts/release_v1/tests/test_release.py` |
| Candidate record and documentation (DM-004, DM-090) | `scripts/docs-matrix candidate record`, called by `build` | migration and deployment against a local copy of `gh-pages` |

## 2026-12-30 Decisions

- **Publication is a copy.** The Dev Container CLI publishes once into a loopback registry under the final names. What it wrote is the candidate, and the publication copies those bytes. So the rehearsed bytes are the published ones, and the publishing host needs neither Node nor a container engine for this step.
- **Package layers are rewritten without times.** The CLI packs a fresh copy, so its layers hold the time of the build. Without the rewrite an unchanged Feature would get a new digest in every release and collide with its own immutable version.
- **The CLI gets a private `TMPDIR`.** It names its temporary directory after the time only; two builds that ran at once mixed their packages.
- **The archive executable prints the release version** by a linker variable. The executable in `workspace/terminal` keeps the version of the Feature, as `terminal-workspace@v3` requires.
- **Completions are generated from `aibox help`** at build time and shipped in the archive. A `completion` command would change the frozen command grammar.
- **No purge in the installer.** v0 and v1 share `~/.config/aibox`; the installation page names the directories.
- **Signature by SSH key over `SHA256SUMS`.** It needs no new tool and no service. The provenance is a local statement and only as trustworthy as that signature.

## 2026-12-30 Found on the way

- `docs-site/content/docs/target-handover.md` linked to another repository. The archive rules of `docs-matrix@v1` refuse that, so no v1 documentation could have been published from `main`. The address is plain text now.
- The digest of `aibox-tex` in `pins.json` was stale on `main`.
- The CLI resolves every reference in `installsAfter`, also those that a project does not select. A Feature that names a private or missing package breaks the build, so all packages have to be public before the release is announced.

## 2026-12-31 Vulnerability scan

`scan` passed on commit `05007ec0` with go1.27.5: `govulncheck` v1.11.0 found nothing that aibox reaches. It names two vulnerabilities in required modules whose code aibox does not call.

## 2026-12-31 Open

- Not tried: a push to ghcr.io, the GitHub release, `verify-published`, and the flow on macOS.
- `preview-sidecar-image-release` in `pins.json` stays unverified until the image is published.

The release notes and the changelog page call no platform qualified. Add a platform there only with recorded evidence of
the host test.

## 2026-12-31 Two guided commands

`prepare` and `publish` (`scripts/release_v1/guided.py`, `toolbox.py`) run the whole release from any clone. The release commit of v1.0.0-beta.1 stays `78a9361c`; the newer checkout only drives.

- Tried on linux/amd64 in a stand-in for the v0 dev container: Debian trixie, Node 26, Python 3.14 of uv, gh 2.46, no Go and no Hugo. The published v0 base image exists only for arm64, so it could not run there.
- `prepare` ran completely against GitHub; the four archives had the checksums of the tested candidate.
- `publish` ran completely against a local origin, a loopback registry and a stand-in for `gh`, with a stop in between and a repeat. `verify-published` and the visibility check on ghcr.io were not part of that run.
- Two builds with different Node versions differ in one Template package, `curated`: the CLI packs its files in the order of the directory. The content is the same. Publish one candidate; do not build again in between.
- Not tried: macOS, arm64, a real login, a real push.

## 2026-12-31 No signature

The owner decided that v1 releases are not signed, like the releases of v0. The decision replaces "Signature by SSH key" above and the word "signs" in Q14 of `audio-bridge` (frozen, unchanged).

- Removed: the command and gate `sign`, the signature step of `prepare`, and `--allowed-signers` of the installer. `standards.toml` holds the exception to `SSC-013`.
- The tools of the release commit `78a9361c` still know the gate. The release file of v1.0.0-beta.1 waives it, so a candidate that is already built stays valid.
- The installer and the installation page of v1.0.0-beta.1 come from that commit and still name `--allowed-signers`. It has no use there.
- `prepare` ran completely in the real v0 dev container on linux/arm64, up to the signature.

## 2026-12-31 Token check and attestation

The first real publication stopped after the tag: ghcr.io answered 403, because the token had the wrong kind or scope. `publish` now finds that before its first change. The started publication goes on with the same candidate.

The owner wants to try immutable releases of GitHub instead of a key. `publish` checks the setting before the release and verifies the attestation after it. The exception to `SSC-013` stays until v1.0.0-beta.1 has a verified attestation.
