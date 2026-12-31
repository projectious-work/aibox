# v1 host run sheet: macOS and Linux arm64

For the owner. It covers the target cells that the cloud machine cannot reach
(T01, T02 and T05 of [04-reuse-targets.md](../product/v1/04-reuse-targets.md)).
The T04 journeys (linux/amd64) are not on this sheet, except as a fallback at
the end. Status per cell:
[Supported targets](../../docs-site/content/docs/supported-targets.md).

No step here was run on a Mac by its author. Stop at the first unexpected
result and send the output.

| Part | Machine | Time, assuming a fast network | Needed for |
|---|---|---|---|
| A | Mac, OrbStack (T01) | 30 minutes | `v1.0.0` |
| B | Mac, Docker Desktop (T02) | 20 minutes | the claim for Docker Desktop |
| C | Linux arm64 (T05), an OrbStack machine will do | 2 hours, unattended | the claim for Linux arm64 |

## A. Mac with OrbStack (T01)

You need OrbStack running, Homebrew, `git`, Go and Node. Everything happens in
`~/aibox-v1-check`. The run creates one container, one image and one home volume.

1. Get the candidate and the pinned Dev Container CLI, and build aibox:

   ```sh
   umask 022
   mkdir ~/aibox-v1-check && cd ~/aibox-v1-check
   git clone https://github.com/projectious-work/aibox.git repo
   git -C repo rev-parse HEAD
   npm install --prefix cli ./repo/tools/vendor/devcontainer-cli-0.89.0.tgz
   ln -s "$(command -v node)" cli/node_modules/.bin/node
   (cd repo && CGO_ENABLED=0 go build -trimpath -o ../aibox ./cmd/aibox)
   cp -R repo/examples/minimal minimal
   cli/node_modules/.bin/devcontainer --version    # expect 0.89.0
   ```

   The link to `node` is needed because aibox does not search
   `/opt/homebrew/bin` for the interpreter of the CLI. With Volta, asdf or mise,
   link the program that `volta which node` (or its counterpart) prints.

2. Write the operator policy outside the project:

   ```sh
   python3 - <<'PY'
   import getpass, hashlib, json, os, shutil, subprocess
   base = os.path.realpath(os.path.expanduser("~/aibox-v1-check"))
   docker = shutil.which("docker")
   engine = subprocess.run([docker, "info", "--format", "{{.ID}}"], capture_output=True, text=True, check=True).stdout.strip()
   policy = {
       "schemaVersion": "aibox.operator-policy/v1",
       "principal": getpass.getuser(),
       "allowedRoots": [base + "/minimal"],
       "executables": {"devcontainer": base + "/cli/node_modules/.bin/devcontainer", "runtime": docker},
       "runtimeContexts": [{"name": "mac", "kind": "docker",
                            "endpointFingerprint": "sha256:" + hashlib.sha256(f"docker\n{engine}\n".encode()).hexdigest()}],
       "operations": ["build_environment", "start_environment", "stop_environment", "remove_environment",
                      "rebuild_environment", "inspect_environment", "inspect_operation"],
       "grants": [],
   }
   path = base + "/policy.json"
   with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
       json.dump(policy, f, indent=2)
   print(path)
   PY
   ```

3. Record the machine, then run the lifecycle. Every command writes its result to `out/`:

   ```sh
   mkdir out
   { sw_vers; uname -m; docker version; docker context show; ./aibox version; } > out/facts.txt 2>&1
   opts=(--project "$PWD/minimal" --policy "$PWD/policy.json" --runtime-context mac --format json)
   ./aibox status "${opts[@]}" > out/1-status.json;  echo "exit $?"
   ./aibox build  "${opts[@]}" > out/2-build.json;   echo "exit $?"
   ./aibox up     "${opts[@]}" > out/3-up.json;      echo "exit $?"
   id=$(docker ps -q --no-trunc --filter "label=devcontainer.local_folder=$PWD/minimal"); echo "$id"
   docker inspect "$id" > out/4-inspect.json
   docker exec "$id" sh -c 'id; echo kept > "$HOME/marker"; ls -l /workspaces/minimal' > out/5-exec.txt 2>&1
   ./aibox stop   "${opts[@]}" > out/6-stop.json;    echo "exit $?"
   ./aibox up     "${opts[@]}" > out/7-up-again.json; echo "exit $?"
   ```

   Expect exit 0 each time. If `up` ends with `postcondition_failed`, the
   message holds the bind path that OrbStack reports: that is the most
   important answer of this run, so send it.

4. Rebuild and remove at the terminal. aibox shows the container ID and asks
   for its first 12 characters:

   ```sh
   ./aibox rebuild --project "$PWD/minimal" --policy "$PWD/policy.json" --runtime-context mac
   id=$(docker ps -q --no-trunc --filter "label=devcontainer.local_folder=$PWD/minimal")
   docker exec "$id" sh -c 'cat "$HOME/marker"'    # expect: kept
   ./aibox remove --project "$PWD/minimal" --policy "$PWD/policy.json" --runtime-context mac
   docker ps -a --filter "label=devcontainer.local_folder=$PWD/minimal"    # expect: no container
   ```

5. Send `out/` and the output of step 4. `out/` holds your login name and
   folder names, so it is not evidence yet; it is redacted before it goes into
   `evidence/v1/`.

6. Clean up. The first two commands list what the run left; remove only what
   you recognise as its own:

   ```sh
   docker volume ls --filter name=aibox-home-
   docker image ls 'vsc-minimal-*'
   docker volume rm VOLUME_NAME
   docker image rm IMAGE_NAME
   ```

## B. Mac with Docker Desktop (T02)

Quit OrbStack, start Docker Desktop and check that `docker context show` names
`desktop-linux`. Run part A again in a second folder, `~/aibox-v1-check-dd`:
replace the folder name in steps 1 and 2.

## C. Linux arm64 (T05)

The V1-05 suite is the only host suite that accepts arm64. The lifecycle suites
refuse any host that is not linux/amd64, so the lifecycle on arm64 needs the
steps of part A on that machine.

```sh
orb create --arch arm64 debian:trixie aibox-v1-arm64
orb -m aibox-v1-arm64 -u root sh -c 'apt-get update && apt-get install -y ca-certificates curl git python3 xz-utils iptables nodejs npm golang docker.io docker-cli docker-buildx && systemctl enable --now docker'
orb -m aibox-v1-arm64 sh -c 'sudo usermod -aG docker "$(id -un)"'
orb restart aibox-v1-arm64
orb -m aibox-v1-arm64
```

Then, inside the machine:

```sh
cd ~ && git clone https://github.com/projectious-work/aibox.git && cd aibox
tests/acceptance/v1-05/run-host.sh debian-13-arm64 --scope sampled
```

The evidence is in `~/aibox-v1-05-evidence/`. For the lifecycle, run part A
there with Linux paths. Debian's Go must be at least the version in `go.mod`;
if it is older, copy an `aibox` for `linux/arm64` into the folder instead.
Afterwards: `orb delete aibox-v1-arm64`.

## Fallback: the linux/amd64 journeys on the Mac

The cloud run of 2026-12-31 passed V1-08, V1-10, V1-14 and V1-15, so this part is
only for a repeat. See
[the record](../../evidence/v1/V1-22-c53e375e/README.md). Each phase creates a disposable
amd64 machine in OrbStack, asks you to authorize it, and deletes it at the end.
Allow several hours per phase, because amd64 is translated on Apple silicon.
From the top folder of a checkout:

```sh
tests/acceptance/run-mac-amd64.sh V1-08 --branch main -- --confirm-disposable --operator-is-human
tests/acceptance/run-mac-amd64.sh V1-10 --branch main
tests/acceptance/run-mac-amd64.sh V1-14 --branch main
tests/acceptance/run-mac-amd64.sh V1-15 --branch main
```

Two V1-09 journeys, J-OI-32 (Codex) and J-OI-33 (Claude Code), need you at the
terminal with both clients signed in:

```sh
tests/acceptance/run-mac-amd64.sh V1-09 --branch main --interactive -- --confirm-disposable --operator-is-human
```

## Steps on linux/amd64 that still need a person

The cloud run could not do these. The scripts take the results from a file,
`--human-evidence FILE`; the head of each script names its format.

| Phase | Journeys and checks | What you need |
|---|---|---|
| V1-09 | J-OI-32, J-OI-33 | Codex and Claude Code, signed in (command above) |
| V1-11 | J-TW-24 `ghosttyTabTitle`, `ghosttyRestored` | Ghostty |
| V1-11 | J-TW-26, the seven checks with a real Claude session | Claude Code, signed in |
| V1-12 | J-TH-33, J-TH-34, and the open steps of J-TH-31 and J-TH-36 | a terminal in which you judge the colours |
| V1-13 | J-PV-36 `browserShowsPdfAndReloads` | a browser |
| V1-13 | J-PV-37 `clientForwardsPort` | an editor that forwards ports |
| V1-17 | J-SB-19; J-SB-18 after V1-11 and V1-12 are complete | a terminal |

J-DR-31 of V1-16 needs no person but a host with cgroup v2.
