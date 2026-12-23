---
title: "SOPS/age encrypted file"
description: "Keep only ciphertext in the project and decrypt by hand to a private directory for a read-only bind."
weight: 60
---

# SOPS/age encrypted file

**Status:** qualified

## When to use

You want the credential versioned as ciphertext with the project, while the age key stays on the host, and you accept a short-lived plaintext file on the host.

## Do not use when

You would decrypt inside `initializeCommand`, a Feature or the image build, or the age key would live in the project, an image or a configuration. Never decrypt silently on `up`.

## Risk

The plaintext exists on the host between the decrypt step and your cleanup, and in the container while it runs. The age key is outside the project; losing it loses the ciphertext.

## Visibility

The decrypted file, while it exists.

## Prerequisites

- `sops` and `age` on the host (check: `command -v sops >/dev/null && command -v age >/dev/null || { echo "missing prerequisite: sops or age" >&2; exit 1; }`; if one is missing, stop, and use neither another mode nor a plaintext copy); the ciphertext `<CIPHERTEXT_FILE>` in the project (the example holds only a placeholder, `example-credential.enc.yaml`); the age key `<AGE_KEY_FILE>` outside the project, the image and every project configuration.
- A private output directory `<PRIVATE_DIR>`: it exists, is owned by you, has mode 0700, and lies outside the project and outside Git. The precheck below enforces this; `sops` does not.
- A work-scoped credential inside the ciphertext.

## Review card

| Field | Value |
|---|---|
| `mode` | `sops-age` |
| `hostSource` | `${localEnv:EXAMPLE_SOPS_OUTPUT}`, set to `<PRIVATE_DIR>/example-credential`, the decrypted output of the manual step |
| `containerTarget` | `/run/secrets/example-credential` |
| `access` | read only (`readonly`) |
| `permissions` | output file mode 0600 in a directory of mode 0700 owned by you, outside the project |
| `lifetime` | from the decrypt step until your cleanup step; in the container while it runs |
| `providerCommand` | `sops decrypt --output`, run by you on the host |
| `devcontainerInput` | `mounts[1]` of `.devcontainer/devcontainer.json` |
| `cleanupStep` | remove the plaintext after the container stops and after any failed start |
| `revocationOwner` | you, who own the ciphertext and the age key, and the provider for the credential inside |
| `grantsHostAccess` | no |

A request that `aibox inspect` classifies as `sensitive` (a `broad_bind_mount`, a `runtime_socket_mount`, `privileged`, a `host_namespace`, a `host_hook`, or a `secret_literal`) must not be approved without review; the [index](_index.md#sensitive-requests) lists them. Approval is a decision of the human operator outside the repository. A checked-in `devcontainer.json`, a Feature, a lifecycle hook or a request from inside the container cannot grant it, and a change of any input of this card needs a new review. Until aibox mediates `build` and `up` (V1-08), the human who runs the native tool directly is the only enforcement point; aibox policy does not mediate a native tool that you invoke yourself. `grantsHostAccess` must be answered `no`: a credential that can reach the daemon host (an SSH key to it, a token for its API) is not approvable as a work credential, and the credential must be work-scoped, granting no access to the daemon host, its runtime API or your own accounts.

`aibox inspect --effective-config` lists the credential-bearing requests of the selected `devcontainer.json` as `data.credentialDelivery`. It is a read-only review aid: it never prints a value, a source path or a secret id, and it does not read Compose files or Feature metadata, which it reports as `not_inspected`.

## Configuration

```jsonc
  "mounts": [
    "source=aibox-home-${devcontainerId},target=/home/aibox,type=volume",
    "type=bind,source=${localEnv:EXAMPLE_SOPS_OUTPUT},target=/run/secrets/example-credential,readonly"
  ]
```

The region is the one between `// BEGIN recipe:sops-age` and `// END recipe:sops-age` in the [example](https://github.com/projectious-work/aibox/tree/main/examples/credential-sops/.devcontainer/devcontainer.json). The project holds only ciphertext; the decrypted file is delivered as one read-only file bind.

**Through aibox.** aibox does not pass `EXAMPLE_SOPS_OUTPUT` to the Dev Container CLI ([variables of a definition](../lifecycle/approval.md#variables-of-a-definition)), so it refuses the recipe as written with `unsupported_definition`. Write the path of the output file in place of the reference: `source=<PRIVATE_DIR>/example-credential` literally, or below `${localEnv:HOME}`.

## Run

Decryption is a manual step that you run on the host, outside the image build, never in `initializeCommand`, a Feature or aibox, and never on `up`. aibox ships no wrapper script.

```sh
umask 077
out=<PRIVATE_DIR>
test -d "$out" && test "$(stat -c %U "$out")" = "$(id -un)" && test "$(stat -c %a "$out")" = 700 || { echo "refused: output directory is not a private directory" >&2; exit 1; }
case "$(realpath "$out")/" in "$(realpath .)"/*) echo "refused: output directory is inside the project" >&2; exit 1;; esac
git -C "$out" rev-parse --git-dir >/dev/null 2>&1 && { echo "refused: output directory is inside a Git work tree" >&2; exit 1; }
SOPS_AGE_KEY_FILE=<AGE_KEY_FILE> sops decrypt --output "$out/example-credential" <CIPHERTEXT_FILE> || { rm -f -- "$out/example-credential"; echo "decrypt failed; no plaintext left" >&2; exit 1; }
test "$(stat -c %a "$out/example-credential")" = 600 || { rm -f -- "$out/example-credential"; echo "refused: output mode is not 0600; plaintext removed" >&2; exit 1; }
export EXAMPLE_SOPS_OUTPUT="$out/example-credential"
devcontainer up --workspace-folder examples/credential-sops
```

The precheck, not `sops`, enforces the directory mode. After the container stops, run the cleanup step below.

## Failure behavior

If the age key is missing, the ciphertext is corrupt, the output directory is not private, or the output cannot be written with mode 0600, the decrypt step fails with `sops`' exit status and a message without a value. No plaintext file remains, the container is not started, and no stale or empty substitute is used. A failed delivery is reported by the native tool at the step that failed, and you record the failed step and the mode (`sops-age`); the message holds no credential value, and no alternative delivery is started.

## Cleanup

What exists afterwards:

| State | Host | Container | Image | Home volume |
|---|---|---|---|---|
| After a normal stop | plaintext stays until you remove it | stopped | ciphertext only if at all | unchanged |
| After a failed start | plaintext may exist; remove it | none if the decrypt failed | none | unchanged |
| After removal | none after your cleanup step; ciphertext and age key unchanged | removed | no plaintext in any layer | stays |

Cleanup is a manual step that you run after the container stops and after any failed start:

```sh
rm -f -- <PRIVATE_DIR>/example-credential
test ! -e <PRIVATE_DIR>/example-credential && echo "plaintext gone"
```

On a journaling or copy-on-write file system or on an SSD, deleting a file is not secure erasure; put `<PRIVATE_DIR>` on a memory-backed directory if that matters. See the [checklist](_index.md#cleanup-archive-retention-and-secure-delete-checklist).

## Rotation

Owner of the step: you. Re-encrypt with a new credential (and a new age key if the old one may be exposed), decrypt again, and recreate the container.

## Revocation

Owner of the step: you, at the provider for the credential, and you for the age key. Removing plaintext does not revoke the credential. Removing a container retains its named home and does not revoke any provider token.

## Platform support

Qualified target: `linux/amd64` with Docker only. Untested until V1-22 (target qualification): Docker Desktop on macOS (`darwin/arm64`), `linux/arm64`, Podman and a remote daemon. A bind source is resolved on the daemon host, not on the machine that runs the client. A remote daemon is untested until V1-22.

## Evidence

No host journey has run yet; this page states the intended behavior and what each journey will check. The host run for `linux/amd64` with Docker records its evidence under `evidence/v1/V1-07-<commit>/` (canary scan table, UIDs, engine and CLI versions, authorization and cleanup state), as booleans, hashes and counts only. Journeys: J-CT-14 (decrypt, precheck, failures and cleanup, with the card recorded first), J-CT-21, J-CT-20.
