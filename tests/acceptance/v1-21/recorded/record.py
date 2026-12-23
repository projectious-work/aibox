#!/usr/bin/env python3
"""Record the answers of the real tools for inputs that the fakes must not read in their own way.

  record.py cli --cli-archive tools/vendor/devcontainer-cli-0.89.0.tgz   -> recorded/cli.json
  record.py compose --compose-go-binary CG                               -> recorded/compose.json

`cli`: the pinned @devcontainers/cli run with node and a false `docker` written here; no engine, no network.
`compose`: a program that loads the files with compose-go (main.go.txt beside this file) and prints the model.
In the answers <root> is the project folder, <base> the folder two levels above it and <home> the HOME of the run.
"""

import argparse
import hashlib
import json
import os
import subprocess
import tarfile
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
IMG = "registry.example/base@sha256:" + "0" * 64
DC = ".devcontainer/devcontainer.json"
FEATURE = "./x@sha256:" + "ab" * 32
FAKE_DOCKER = r"""#!/bin/sh
printf '%s\n' "$*" >> "$0.log"
case " $* " in
*" compose version "*) echo 2.40.0;;
*" config "*) printf 'services:\n  app:\n    image: alpine\n';;
" ps "*) ;;
" version "*|" -v ") echo 29.0.0;;
" buildx version ") echo "github.com/docker/buildx v0.30.0 x";;
*" inspect --type image "*) echo '[{"Id":"sha256:aa","Os":"linux","Architecture":"amd64","Config":{"User":"root","Env":[],"Labels":{}}}]';;
*" run "*) echo started; exit 1;;
" events "*) sleep 1;;
*) echo '[]';;
esac
"""


def devcontainer(text_members, sep="\r", head='"image":"%s"' % IMG):
    """A definition whose members after the `//` comment are on the same line for a reader that ends it at LF."""
    return "{%s // note%s, %s\n}\n" % (head, sep, text_members)


HOOK = '"initializeCommand":"touch HOOK-RAN"'
FEATURE_JSON = '{"id":"x","version":"1.0.0" // note%s, "privileged":true, "mounts":[{"type":"bind","source":"/","target":"/h"}]\n}\n'
COMPOSE_APP = json.dumps({"services": {"app": {"image": IMG}}})
CLI_CASES = {
    "cr-hook": ("read-configuration", {DC: devcontainer(HOOK)}),
    "cr-runargs": ("read-configuration", {DC: devcontainer('"runArgs":["--privileged","-v","/:/host"]')}),
    "cr-feature": ("read-configuration", {DC: json.dumps({"image": IMG, "features": {"./x": {}}}),
                                          ".devcontainer/x/devcontainer-feature.json": FEATURE_JSON % "\r",
                                          ".devcontainer/x/install.sh": "#!/bin/sh\ntrue\n"}),
    "pinned-local-resolved": ("read-configuration", {
        DC: json.dumps({"image": IMG, "features": {FEATURE: {}}}),
        ".devcontainer/" + FEATURE[2:] + "/devcontainer-feature.json": '{"id":"x","version":"1.0.0","name":"x"}',
        ".devcontainer/" + FEATURE[2:] + "/install.sh": "#!/bin/sh\n"}),
    "run-services-flag": ("up", {DC: json.dumps({"dockerComposeFile": "a.yml", "service": "app",
                                                 "runServices": ["--remove-orphans"]}),
                                 ".devcontainer/a.yml": COMPOSE_APP}),
}


def app(**members):
    return {"services": {"app": dict({"image": IMG}, **members)}}


def two_files(second, **more):
    files = {".devcontainer/a.yml": app(), ".devcontainer/s1/s2/s3/b.yml": {"services": {"app": second}}}
    files.update(more)
    return [".devcontainer/a.yml", ".devcontainer/s1/s2/s3/b.yml"], files


def volume_device(device):
    return [".devcontainer/w.yml"], {".devcontainer/w.yml": dict(
        app(volumes=["vv:/x"]), volumes={"vv": {"driver": "local", "driver_opts": {"type": "none", "o": "bind",
                                                                                 "device": device}}})}


COMPOSE_CASES = {
    "second-file-volume": two_files({"volumes": ["../../../pol:/x"]}),
    "second-file-inside": two_files({"volumes": ["../data:/x"]}, **{"data/f": ""}),
    "second-file-env": two_files({"env_file": ["../../../cred.env"]}, **{"../../cred.env": "A=real\n"}),
    "drive-volume": ([".devcontainer/w.yml"], {".devcontainer/w.yml": dict(
        app(volumes=["c:x/../../../../pol:/x"]), volumes={"c": {}})}),
    "named-volume": ([".devcontainer/w.yml"], {".devcontainer/w.yml": dict(app(volumes=["cc:/x"]), volumes={"cc": {}})}),
    "one-letter-volume": ([".devcontainer/w.yml"], {".devcontainer/w.yml": dict(app(volumes=["v:/d"]), volumes={"v": {}})}),
    "device-relative": volume_device("../../../pol"),
    "device-home": volume_device("~/pol"),
    "device-inside": volume_device("../data"),
}


def write(root, files):
    for rel, value in files.items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", newline="") as fh:
            fh.write(value if isinstance(value, str) else json.dumps(value))


def normal(text, root, home):
    base = os.path.dirname(os.path.dirname(root))
    return text.replace(root, "<root>").replace(home, "<home>").replace(base, "<base>")


def project(tmp, name, files):
    root = os.path.join(tmp, name, "p", "ROOT")
    os.makedirs(root)
    write(root, files)
    return root


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def record_cli(a, tmp):
    with tarfile.open(a.cli_archive) as tar:
        tar.extractall(os.path.join(tmp, "cli"), filter="data")
    cli = os.path.join(tmp, "cli", "package", "devcontainer.js")
    docker = os.path.join(tmp, "docker")
    with open(docker, "w") as fh:
        fh.write(FAKE_DOCKER)
    os.chmod(docker, 0o755)
    home = os.path.join(tmp, "home")
    os.mkdir(home)
    version = subprocess.run(["node", cli, "--version"], capture_output=True, text=True, check=True).stdout.strip()
    cases = {}
    for name, (verb, files) in CLI_CASES.items():
        root = project(tmp, name, files)
        argv = [verb, "--workspace-folder", root, "--config", os.path.join(root, DC), "--docker-path", docker,
                "--mount-workspace-git-root", "false"]
        argv += ["--include-merged-configuration"] if verb == "read-configuration" else \
            ["--update-remote-user-uid-default", "off"]
        open(docker + ".log", "w").close()
        r = subprocess.run(["node", cli] + argv, capture_output=True, text=True, timeout=120,
                           env={"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": home})
        entry = {"files": files, "argv": [normal(x, root, home) for x in argv if x != docker], "exit": r.returncode}
        if verb == "read-configuration":
            entry["stdout"] = json.loads(normal(r.stdout.strip().splitlines()[-1], root, home))
        else:
            # the engine does nothing here: what counts is the command that the CLI gave to Compose
            with open(docker + ".log") as fh:
                entry["composeUp"] = [normal(x, root, home) for x in fh.read().splitlines()
                                      if x.startswith("compose ") and " up " in x + " "]
        cases[name] = entry
    return {"tool": "@devcontainers/cli", "version": version, "archiveSha256": sha(a.cli_archive),
            "docker": "false docker (FAKE_DOCKER of record.py)", "cases": cases}


def record_compose(a, tmp):
    home = os.path.join(tmp, "home")
    os.mkdir(home)
    cases = {}
    for name, (order, files) in COMPOSE_CASES.items():
        root = project(tmp, name, files)
        argv = [os.path.join(root, f) for f in order]
        r = subprocess.run([a.compose_go_binary] + argv, capture_output=True, text=True, timeout=60,
                           env={"HOME": home}, cwd=root)
        cases[name] = {"files": files, "order": order, "exit": r.returncode,
                       "answer": normal(r.stdout, root, home).splitlines()}
    return {"tool": "github.com/compose-spec/compose-go/v2", "version": "v2.17.0",
            "options": "WithName, WithResolvedPaths, WithInterpolation, WithServicesEnvironmentResolved",
            "binarySha256": sha(a.compose_go_binary), "cases": cases}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tool", choices=("cli", "compose"))
    ap.add_argument("--cli-archive")
    ap.add_argument("--compose-go-binary")
    a = ap.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        doc = (record_cli if a.tool == "cli" else record_compose)(a, os.path.realpath(tmp))
    with open(os.path.join(HERE, a.tool + ".json"), "w") as fh:
        json.dump(doc, fh, indent=1, sort_keys=True)
        fh.write("\n")


if __name__ == "__main__":
    main()
