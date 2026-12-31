# Release process of the v1 line

`scripts/release-v1` builds one candidate from a clean commit, checks it, and later publishes exactly those bytes. It needs Python 3.9, Go (it fetches the pinned toolchain itself), Node and `gh`; the documentation also needs Hugo Extended and `jq`. It runs on Linux and macOS, without a container engine. `scripts/maintain.sh` is the v0 tool and has no part in this.

## Two commands

From any clone of this repository, on macOS or inside the dev container that the v0 line builds:

```sh
scripts/release-v1 prepare $V   # tools, candidate, gates, documentation rehearsal; publishes nothing
scripts/release-v1 publish $V   # every publication step in order, each with a question
```

They run the steps 2, 3 and 5 to 10 below. Steps 1 and 4 come first: the release commit is on `main`.

- `scripts/release_v1/releases/v$V.json` names the release commit, the checksums of the four tested archives, and gates that the tools of that commit still ask for although they were dropped (`waive`). It lands on `main` after the release commit. Without that file, pass `--commit`.
- The release is built and published from a clean clone in `dist/release-source/`, with the scripts of the release commit. The branch and the local changes of your checkout do not matter.
- Both commands can be repeated. What is done is skipped, also after a stop in the middle.
- On Linux, a missing Go or Hugo Extended is downloaded into `dist/release-tools/` and checked against a fixed checksum. The v0 dev container has neither. On macOS the command names the `brew` package.
- One GitHub login is enough: `gh auth login --hostname github.com --git-protocol https --web --scopes write:packages`. The commands hand it to git and to the registry without storing it. ghcr.io takes no fine-grained tokens: `publish` checks the token with an empty upload before it changes anything, and explains how to pass a classic token in `AIBOX_REGISTRY_TOKEN`.
- Before the GitHub release, `publish` checks that immutable releases are on in the repository settings. GitHub then locks the tag and the files and attests them. `publish` verifies that attestation with `gh release verify` and `verify-asset`; on Linux it downloads a current `gh` when the present one is too old. Typing `without` publishes without an attestation, and the record says so.

The rest of this page explains the single steps. Nothing before step 6 leaves the machine, except the push of the release branch and of the tag.

## Before the first v1 publication (once)

1. Apply `docs/dev-notes/V1-19-lts-v0-port.patch` on a branch of `lts/v0` and merge it (done with pull request 628). Otherwise the v0 line cannot publish documentation after step 2.
2. Migrate the documentation site (`publish` does it when it is open): `scripts/deploy-docs.sh --line v1.x --migrate --dry-run`, then without `--dry-run`.

## Release

Set the version: `V=1.0.0-beta.1`.

1. Prepare `release/v$V` from `main`. The commit `chore(release): v$V` holds `release-notes/v$V.md`, the changelog page `docs-site/content/changelog/release-v<version with dashes>.md`, and the generated files that moved:

   ```sh
   scripts/release-v1 notices --write
   scripts/release-v1 pins --write
   ```

2. Build the candidate from the committed release branch, and run the gates:

   ```sh
   scripts/release-v1 build $V
   scripts/release-v1 rehearse $V
   scripts/release-v1 scan $V
   ```

3. Rehearse the documentation with the candidate record:

   ```sh
   scripts/deploy-docs.sh --line v1.x --version v$V --candidate dist/release/v$V/candidate-v$V.json --dry-run
   ```

4. Merge the pull request of the release branch (squash). The tree of the squash commit must equal the tree of the candidate. If `main` moved in between, update the release branch and build again.
5. Tag the squash commit: `git tag -a v$V -m "aibox v$V" <commit> && git push origin v$V`.
6. Publish the OCI artifacts. Log in with a token that may write packages (`docker login ghcr.io`, or `AIBOX_REGISTRY_USER` and `AIBOX_REGISTRY_TOKEN`):

   ```sh
   scripts/release-v1 publish-oci $V --dry-run
   scripts/release-v1 publish-oci $V
   ```

7. Make the new packages public. GitHub creates every package as private, also when its repository is public, and a public package can never become private again. `scripts/release-v1 visibility $V` prints the settings page of every package that is still private. All of them have to be public: a Feature names others in `installsAfter`, and the Dev Container CLI stops the build when it cannot read one of those, even if the project did not select it.
8. Publish the GitHub release: `scripts/release-v1 publish-github $V`.
9. Verify what was published, without credentials: `scripts/release-v1 verify-published $V`.
10. Publish the documentation: the command of step 3 without `--dry-run`.

## What the candidate holds

`dist/release/v$V/` is not committed. Keep it: the publication needs it and it is the evidence of the release.

| Path | Content |
|---|---|
| `assets/` | The files of the GitHub release: four archives (executable, completions, licence, notices), an SBOM (SPDX 2.3) per archive and one for all OCI artifacts, the provenance, the installer, `SHA256SUMS` |
| `oci/` | The exact manifests and blobs of the Features, the Templates and the preview image |
| `candidate-v$V.json` | The candidate record of the documentation |
| `release-record.json` | Source, tools, digests, and every step with its real outcome |

## Rules that the tool enforces

- No key of ours signs a release. The attestation of GitHub covers the tag and the files of the release, not the packages on ghcr.io. Those are covered through the provenance file, which is one of the attested files and names the digest of every package.
- Immutable releases are a setting of the whole repository. The host phase of v0 (`scripts/release_host_publish.py` on `lts/v0`) adds the macOS archives after the publication, and GitHub refuses that for an immutable release. Switch the setting off before a v0 release, or change that phase to publish a draft.
- Releases are not signed, like those of v0. Without the attestation, `SHA256SUMS`, the SBOMs and the provenance only describe the files (exception to `SSC-013` in `standards.toml`).
- One toolchain (`GO_TOOLCHAIN` in `scripts/release_v1/core.py`). The gate image and the digests in `features/src/workspace/preview/pins.json` belong to it; change them together.
- A published full version is immutable. When a Feature changed, raise its `featureVersion`; `publish-oci` refuses another content under a published version. Feature versions are independent of the version of aibox.
- `aibox version` of the archives prints the version of the release. The `aibox` in the Feature `workspace/terminal` prints the version of that Feature (`terminal-workspace@v3`).
- A gate that has not passed stops the publication. `--waive GATE=REASON` goes on and writes the reason into the release record.
- No v1 release is marked "latest" on GitHub, not even a stable one. The installer and the updater of v0 follow that mark and know only v0 archives. Moving it is part of the decision to replace v0.

## When something fails

`publish-oci` can be repeated: what is there already is skipped. `publish-github` leaves a draft when the uploaded bytes differ; delete the draft and repeat. A faulty published release is never rebuilt: withdraw its documentation (`scripts/deploy-docs.sh --line v1.x --withdraw v$V`) and release the next version.
