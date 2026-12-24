#!/usr/bin/env python3
"""Record the answers of the real tools for inputs that the fakes must not read in their own way.

  record.py cli --cli-archive tools/vendor/devcontainer-cli-0.89.0.tgz   -> recorded/cli.json
  record.py compose --compose-go-binary CG                               -> recorded/compose.json
  record.py generated --cli-archive tools/vendor/devcontainer-cli-0.89.0.tgz -> recorded/generated.json
                              (with --compose-go-binary CG for the cases whose `config` answer is compose-go's)

`cli`: the pinned @devcontainers/cli run with node and a false `docker` written here; no engine, no network.
`compose`: a program that loads the files with compose-go (main.go.txt beside this file) and prints the model.
`generated`: `build` and `up` of the pinned CLI on Compose definitions without Features, with a false `docker` (a
Python program written here) that keeps the Compose files that the CLI generates.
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
    # where the reader of the CLI ends a `//` comment, and which of two members of one name it takes
    "line-separator-runargs": ("read-configuration", {DC: devcontainer('"runArgs":["--privileged"]', "\u2028")}),
    "next-line-runargs": ("read-configuration", {DC: devcontainer('"runArgs":["--privileged"]', "\x85")}),
    "duplicate-member": ("read-configuration", {
        DC: '{"image":"%s", "runArgs":[], "runArgs":["--privileged"]}\n' % IMG}),
    "byte-order-mark": ("read-configuration", {
        DC: '\ufeff{"image":"%s", "runArgs":["--privileged"],}\n' % IMG}),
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
    # relative to which folder a path is read: long form, a default of a variable, a file that `extends` names
    "second-file-long": two_files({"volumes": [{"type": "bind", "source": "../../../pol", "target": "/x"}]}),
    "default-volume": two_files({"volumes": ["${NOT_SET:-../../../pol}:/x"]}),
    "home-volume": ([".devcontainer/w.yml"], {".devcontainer/w.yml": app(volumes=["~/pol:/x"])}),
    "extends-volume": ([".devcontainer/w.yml"], {
        ".devcontainer/w.yml": {"services": {"app": {"extends": {"file": "s1/s2/s3/b.yml", "service": "base"}}}},
        ".devcontainer/s1/s2/s3/b.yml": {"services": {"base": {"image": IMG, "volumes": ["../../../../pol:/x"]}}}}),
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


FAKE_ENGINE = r"""#!/usr/bin/env python3
import json, os, shutil, subprocess, sys
a = sys.argv[1:]
here = os.path.dirname(os.path.abspath(__file__))
def say(text=""):
    print(text)
    raise SystemExit(0)
if "compose" in a[:1] and "version" in a:
    say("2.40.0")
if a[:1] == ["compose"]:
    files = [a[i + 1] for i, x in enumerate(a) if x == "-f"]
    if "config" in a and os.path.exists(os.path.join(here, "compose-go")):
        # the model as compose-go writes it, without the first line that main.go.txt adds
        cg = open(os.path.join(here, "compose-go")).read()
        model = subprocess.run([cg, files[0]], capture_output=True, check=True).stdout.split(b"\n", 1)[1]
        open(os.path.join(here, "gen", "config"), "wb").write(model)
        sys.stdout.buffer.write(model)
        raise SystemExit(0)
    if "config" in a:
        doc = json.load(open(files[0]))
        folder = os.path.dirname(files[0])
        for service in doc["services"].values():
            if "build" in service:
                build = service["build"]
                build["context"] = os.path.normpath(os.path.join(folder, build.get("context", ".")))
        say(json.dumps(doc))
    verb = "build" if "build" in a else "up" if "up" in a else None
    for path in files:
        name = os.path.basename(path)
        if verb and name.startswith("docker-compose.devcontainer."):
            shutil.copy(path, os.path.join(here, "gen", verb + "-" + name.split(".")[2].split("-")[0]))
    say()
if a[:1] == ["inspect"] and "image" in a:
    say(json.dumps([{"Id": "sha256:" + "ba" * 32, "Architecture": "amd64", "Os": "linux",
                     "Config": {"User": "imguser", "Env": [], "Labels": {}, "Cmd": ["sh"]}}]))
if a[:1] == ["buildx"] and "version" in a:
    say("github.com/docker/buildx v0.30.0 x")
if a[:1] in (["version"], ["-v"]):
    say("Docker version 29.0.0")
if a[:1] in (["ps"], ["events"], ["buildx"], ["build"], ["tag"]):
    say()
say("[]")
"""


def composed(service, extra_files=None, top=None, **configuration):
    files = {DC: dict({"dockerComposeFile": "a.yml", "service": "app", "workspaceFolder": "/w"}, **configuration),
             ".devcontainer/a.yml": dict(top or {}, services={"app": service})}
    files.update(extra_files or {})
    return files


def built(dockerfile, **build):
    return composed({"build": dict({"context": ".", "dockerfile": "Dockerfile"}, **build), "volumes": ["..:/w"]},
                    {".devcontainer/Dockerfile": dockerfile})


FROM = "FROM registry.example/base\n"
LOCAL_FEATURE = {".devcontainer/x/devcontainer-feature.json": '{"id":"x","version":"1.0.0","name":"x"}',
                 ".devcontainer/x/install.sh": "true\n"}
MEMBERS = {"containerUser": "dev", "capAdd": ["SYS_PTRACE"], "securityOpt": ["seccomp=unconfined"],
           "mounts": ["type=bind,source=/srv/data,target=/data", "type=volume,source=cache,target=/cache"],
           "init": True, "privileged": False, "containerEnv": {"A": "b"}}
GENERATED_CASES = {
    "build-unnamed-stage": built(FROM + "USER app\n"),
    "build-named-stage": built(FROM.rstrip() + " AS dev-1\nUSER app\n"),
    "build-target": dict(built(FROM.rstrip() + " AS a\nFROM registry.example/base AS b\n", target="a")),
    "build-ghost-from": built(FROM + "RUN <<EOF\nFROM x AS ghost\nEOF\n"),
    "build-next-line-label": built(FROM.rstrip() + " AS a\x85x-evil:\x85y\n"),
    "build-members": composed({"build": {"context": "."}, "volumes": ["..:/w"]},
                              {".devcontainer/Dockerfile": FROM}, **MEMBERS),
    "feature-build": composed({"build": {"context": "."}, "volumes": ["..:/w"]},
                              {".devcontainer/Dockerfile": FROM + "USER app\n", **LOCAL_FEATURE},
                              features={"./x": {}}),
    "feature-build-target": composed({"build": {"context": ".", "target": "a"}, "volumes": ["..:/w"]},
                                     {".devcontainer/Dockerfile": FROM.rstrip() + " AS a\nUSER app\nFROM a AS b\n",
                                      **LOCAL_FEATURE}, features={"./x": {}}),
    "feature-image": composed({"image": "registry.example/base", "volumes": ["..:/w"]}, dict(LOCAL_FEATURE),
                              features={"./x": {}}),
    "image-plain": composed({"image": "registry.example/base", "volumes": ["..:/w"]}),
    "image-members": composed({"image": "registry.example/base", "volumes": ["..:/w"]},
                              top={"version": "3.8"}, **MEMBERS),
}


def stages(value, **members):
    """A build with a target that is not the last stage, and a value of several lines before the `target:` line."""
    service = {"build": {"context": ".", "target": "dev", "labels": {"a": value}}}
    service.update(members.pop("service", {}))
    return composed(service, {".devcontainer/Dockerfile": "FROM registry.example/base AS dev\nUSER one\n"
                                                          "FROM registry.example/base AS other\nUSER two\n",
                              **members.pop("files", {})}, **members)


# a value of several lines that ends in U+2028 or U+2029: compose-go writes no line feed after it, and the CLI, which
# ends a line at LF or CR only, takes the next line for a part of the value. The twin ends in LF.
CONFIG_CASES = {
    "line-end-lf": stages("x\ny\n"),
    "line-end-u2028": stages("x\ny\u2028"),
    "line-end-u2029": stages("x\ny\u2029"),
    "line-end-u2028-feature": stages("x\ny\u2028", files=dict(LOCAL_FEATURE), features={"./x": {}}),
}


def with_feature(dockerfile):
    return composed({"build": {"context": "."}, "volumes": ["..:/w"]},
                    {".devcontainer/Dockerfile": dockerfile, **LOCAL_FEATURE}, features={"./x": {}})


# what the CLI writes for the Dockerfiles that `imageuser-rule-*` of the suite holds against aibox
F = "FROM registry.example/base"
for name_, text_ in (("env-same-instruction", F + "\nENV A=app B=$A\nUSER $B\n"),
                     ("parent-stage-arg", F + " AS a\nARG U=app\nFROM a\nUSER $U\n"),
                     ("empty-user", F + "\nARG U=\nUSER $U\n"),
                     ("onbuild", F + " AS a\nUSER app\nONBUILD USER root\nFROM a\n")):
    GENERATED_CASES["rule-" + name_] = with_feature(text_)


def record_generated(a, tmp):
    with tarfile.open(a.cli_archive) as tar:
        tar.extractall(os.path.join(tmp, "cli"), filter="data")
    cli = os.path.join(tmp, "cli", "package", "devcontainer.js")
    home = os.path.join(tmp, "home")
    os.mkdir(home)
    cases = {}
    wanted = dict(GENERATED_CASES, **(CONFIG_CASES if a.compose_go_binary else {}))
    for name, files in wanted.items():
        root = project(tmp, name, files)
        engine = os.path.join(tmp, name, "engine")
        os.makedirs(os.path.join(engine, "gen"))
        docker = os.path.join(engine, "docker")
        with open(docker, "w") as fh:
            fh.write(FAKE_ENGINE)
        os.chmod(docker, 0o755)
        if name in CONFIG_CASES:
            with open(os.path.join(engine, "compose-go"), "w") as fh:
                fh.write(os.path.abspath(a.compose_go_binary))
        entry = {"files": files, "exit": {}, "generated": {}}
        for verb in ("build", "up"):
            argv = ["node", cli, verb, "--workspace-folder", root, "--config", os.path.join(root, DC),
                    "--docker-path", docker]
            if verb == "up":
                argv += ["--mount-workspace-git-root", "false", "--update-remote-user-uid-default", "off"]
            r = subprocess.run(argv, capture_output=True, text=True, timeout=120,
                               env={"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": home, "TMPDIR": engine})
            entry["exit"][verb] = r.returncode
            for made in sorted(os.listdir(os.path.join(engine, "gen"))):
                if made.startswith(verb + "-"):
                    with open(os.path.join(engine, "gen", made), encoding="utf-8", newline="") as fh:
                        entry["generated"][made] = normal(fh.read(), root, home).replace(engine, "<tmp>")
        if name in CONFIG_CASES:
            with open(os.path.join(engine, "gen", "config"), encoding="utf-8", newline="") as fh:
                entry["composeConfig"] = normal(fh.read(), root, home)
        cases[name] = entry
    version = subprocess.run(["node", cli, "--version"], capture_output=True, text=True, check=True).stdout.strip()
    return {"tool": "@devcontainers/cli", "version": version, "archiveSha256": sha(a.cli_archive),
            "composeGo": "v2.17.0" if a.compose_go_binary else None,
            "docker": "false docker (FAKE_ENGINE of record.py)", "cases": cases}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tool", choices=("cli", "compose", "generated"))
    ap.add_argument("--cli-archive")
    ap.add_argument("--compose-go-binary")
    a = ap.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        doc = {"cli": record_cli, "compose": record_compose, "generated": record_generated}[a.tool](a, os.path.realpath(tmp))
    with open(os.path.join(HERE, a.tool + ".json"), "w") as fh:
        json.dump(doc, fh, indent=1, sort_keys=True)
        fh.write("\n")


if __name__ == "__main__":
    main()
