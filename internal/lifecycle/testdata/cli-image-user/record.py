#!/usr/bin/env python3
"""Records what the pinned Dev Container CLI writes for the image user (LC-390).

    python3 -I record.py <repository root>

It unpacks tools/vendor/devcontainer-cli-0.89.0.tgz, runs `devcontainer build`
for a Compose definition once per case against a fake docker, with a local
Feature and, for the cases of NO_FEATURES, also without one, and writes
answers.json from the override file that the CLI generates.
It needs node; it needs no engine and no network.
"""
import json, os, re, shutil, subprocess, sys, tarfile, tempfile

VERSION = "0.89.0"
IMAGES = {"base": {"user": "imguser", "env": ["FROMIMG=envuser", "SHARED=fromimage"]},
          "other": {"user": "otheruser"}}

FAKE = r'''#!/usr/bin/env python3
import sys, os, json, shutil
log, a = os.environ['FAKE_LOG'], sys.argv[1:]
if a[:1] == ['compose']:
    if 'version' in a: print('2.29.0')
    elif 'config' in a: sys.stdout.write(open(a[a.index('-f') + 1]).read())
    elif 'build' in a:
        files = [a[i+1] for i, x in enumerate(a) if x == '-f']
        shutil.copy(files[-1], os.path.join(log, 'override.yml'))
elif a[:1] == ['inspect'] or a[:2] == ['image', 'inspect']:
    images = json.load(open(os.path.join(log, 'images.json')))
    if a[-1] not in images:
        print('[]'); sys.exit('Error: No such object')
    image = images[a[-1]]
    print(json.dumps([{"Id": "sha256:" + "a"*64, "Architecture": "amd64", "Os": "linux",
        "Config": {"User": image.get('user', ''), "Env": image.get('env', []), "Labels": {}}}]))
elif a[:1] == ['pull']: sys.exit(1)
elif a[:1] == ['buildx']: print('github.com/docker/buildx v0.17.0 x')
elif '-v' in a or 'version' in a: print('Docker version 27.0.0')
'''

H = "FROM base\nUSER app\n"
INJECT = "root\n    privileged: true"
CASES = [
    ("plain", H),
    ("lower-case", "from base\nuser app\n"),
    ("indented", "  FROM base\n\tUSER app\n"),
    ("crlf", "FROM base\r\nUSER app\r\n"),
    ("group", "FROM base\nUSER app:grp extra\n"),
    ("numbers", "FROM base\nUSER 1000:1000\n"),
    ("quoted", 'FROM base\nUSER "app"\n'),
    ("equals-sign", "FROM base\nUSER a=b\n"),
    ("no-user", "FROM base\nRUN true\n"),
    ("platform", "FROM --platform=linux/amd64 base\nUSER app\n"),
    ("comment", H + "# USER root\n"),
    ("comment-in-continuation", "FROM base\nRUN echo \\\n# USER c\nUSER app\n"),
    ("heredoc-user", H + "RUN <<EOF\nUSER root\nEOF\n"),
    ("copy-heredoc-user", H + "COPY <<-EOT /etc/x\n\tUSER root\n\tEOT\n"),
    ("continuation-user", H + "RUN echo \\\nUSER root\n"),
    ("escape-directive", "# escape=`\nFROM base\nUSER app\nRUN echo `\nUSER root\n"),
    ("split-user", "FROM base\nUSER \\\napp\n"),
    ("user-on-next-line", H + "RUN echo USER\nUSER\n root\n"),
    ("byte-order-mark", "\ufeff" + H),
    ("no-break-space", H + "\u00a0USER root\n"),
    ("vertical-tab", H + "\x0bUSER root\n"),
    ("carriage-return", H + "RUN x\rUSER root\n"),
    ("line-separator", H + "RUN x\u2028USER root\n"),
    ("long-s", H + "u\u017fer root\n"),
    ("heredoc-from", H + "RUN <<EOF\nFROM other\nEOF\n"),
    ("heredoc-from-labelled", H + "RUN <<EOF\nFROM other AS ghost\nEOF\n"),
    ("continuation-from", H + "RUN echo \\\nFROM other\n"),
    ("python-heredoc-earlier-stage", "FROM base AS a\nRUN <<EOF python3\nfrom os import path\nEOF\nFROM base\nUSER app\n"),
    ("heredoc-from-same-user", H + "RUN <<EOF\nFROM other\nUSER app\nEOF\n"),
    ("labelled-from-behind-no-break-space", H + "RUN <<EOF\n\u00a0FROM other AS ghost\nEOF\n", {}, None, {"ghost": {}}),
    ("global-arg-over-image-env", "ARG FROMIMG=global\nFROM base\nUSER $FROMIMG\n"),
    ("image-env", "FROM base\nUSER $FROMIMG\n"),
    ("parent-stage-arg", "FROM base AS a\nARG U=parent\nFROM a\nUSER $U\n"),
    ("parent-stage-env", "FROM base AS a\nENV U=parent\nFROM a\nUSER $U\n"),
    ("parent-stage-user", "FROM base AS a\nUSER parent\nFROM a\n"),
    ("two-stages", "FROM base AS a\nUSER one\nFROM base\nUSER two\n"),
    ("stage-case", "FROM base AS Build\nUSER x\nFROM build\n"),
    ("arg-as-image", "ARG B=base\nFROM ${B} AS a\n"),
    ("arg-default", "FROM base\nARG U=dev\nUSER ${U}\n"),
    ("arg-given", "FROM base\nARG U=dev\nUSER $U\n", {"U": "given"}),
    ("global-arg-given", "ARG U=dev\nFROM base\nARG U\nUSER $U\n", {"U": "given"}),
    ("env-over-arg", "FROM base\nARG U=a\nENV U=b\nUSER $U\n", {"U": "c"}),
    ("empty-argument-over-env", "FROM base\nENV U=env\nARG U\nUSER $U\n", {"U": ""}),
    ("user-line-as-definition", "FROM base\nENV node=app\nUSER node x\nUSER $node\n"),
    ("env-space-form", "FROM base\nENV U two\nUSER $U\n"),
    ("env-quoted", 'FROM base\nENV U="two"\nUSER $U\n'),
    ("env-second-pair", "FROM base\nENV A=1 U=two\nUSER $U\n"),
    ("default-operator", "FROM base\nUSER ${U:-node}\n"),
    ("default-operator-set", "FROM base\nARG U=x\nUSER ${U:-node}\n"),
    ("alternate-operator", "FROM base\nARG U=x\nUSER ${U:+node}\n"),
    ("operator-without-colon", "FROM base\nUSER ${U-x}\n"),
    ("escaped-dollar", "FROM base\nENV U=a\nUSER \\$U\n"),
    ("target-first", "FROM base AS a\nUSER one\nFROM base AS b\nUSER two\n", {}, "a"),
    ("target-other-case", "FROM base AS a\nUSER one\nFROM base AS b\nUSER two\n", {}, "A"),
    ("syntax", "# syntax=docker/dockerfile:1.4\n" + H),
    ("arg-line-break", "FROM base\nARG U\nUSER $U\n", {"U": INJECT}),
    ("hidden-by-continuation", "FROM base\nARG U\nUSER app\nRUN true \\\nUSER $U\n", {"U": INJECT}),
    ("hidden-by-heredoc", "FROM base\nARG U\nUSER app\nRUN <<EOF\nUSER $U\nEOF\n", {"U": INJECT}),
    ("hidden-image-env", "FROM evil\nUSER app\nRUN <<EOF\nUSER $X\nEOF\n", {}, None, {"evil": {"env": ["X=" + INJECT]}}),
    # the name of the base stage, unquoted in the generated file
    ("stage-name", "FROM base AS dev\nUSER app\n"),
    ("stage-name-next-line", "FROM base AS dev\u0085privileged:true\nUSER app\n"),
    ("stage-name-brace", "FROM base AS dev{x}\nUSER app\n"),
    ("stage-name-not-ascii", "FROM base AS d\u00e9v\nUSER app\n"),
    ("stage-name-in-heredoc", H + "RUN <<EOF\nFROM other AS dev\u0085x:y\nEOF\n"),
]
NO_FEATURES = ["plain", "heredoc-from", "heredoc-from-labelled", "stage-name", "stage-name-next-line",
               "stage-name-brace", "stage-name-not-ascii", "stage-name-in-heredoc"]


def main(root):
    work = tempfile.mkdtemp(prefix="cli-image-user-")
    with tarfile.open(os.path.join(root, "tools/vendor/devcontainer-cli-%s.tgz" % VERSION)) as archive:
        archive.extractall(work + "/cli", filter="data")
    fake = work + "/docker"
    with open(fake, "w") as f:
        f.write(FAKE)
    os.chmod(fake, 0o755)
    answers = []
    runs = [(c, True) for c in CASES] + [(c, False) for c in CASES if c[0] in NO_FEATURES]
    for case, features in runs:
        name, dockerfile, args, target, images = list(case) + [{}, None, {}][len(case) - 2:]
        if not features:
            name += "-without-features"
        top = tempfile.mkdtemp(prefix=name, dir=work)
        d, log = top + "/proj/.devcontainer", top + "/log"
        os.makedirs(d + "/feat"), os.makedirs(log)
        images = {**IMAGES, **images}
        write = lambda path, text: open(path, "w", encoding="utf-8", newline="").write(text)
        write(log + "/images.json", json.dumps(images))
        write(d + "/Dockerfile", dockerfile)
        build = {"context": d, "dockerfile": "Dockerfile"}
        if args:
            build["args"] = args
        if target is not None:
            build["target"] = target
        write(d + "/compose.yml", json.dumps({"services": {"app": {"build": build}}}))
        write(d + "/devcontainer.json", json.dumps({"dockerComposeFile": "compose.yml", "service": "app",
                                                      **({"features": {"./feat": {}}} if features else {})}))
        write(d + "/feat/devcontainer-feature.json", json.dumps({"id": "feat", "version": "1.0.0", "name": "feat"}))
        write(d + "/feat/install.sh", "#!/bin/sh\n")
        run = subprocess.run(["node", work + "/cli/package/devcontainer.js", "build", "--workspace-folder", top + "/proj",
                              "--docker-path", fake, "--user-data-folder", top + "/ud"],
                             capture_output=True, timeout=120, env={**os.environ, "FAKE_LOG": log})
        user = base = None
        if os.path.exists(log + "/override.yml"):
            text = open(log + "/override.yml", encoding="utf-8").read()
            m = re.search(r"- _DEV_CONTAINERS_IMAGE_USER=(.*?)\n      (?:  - |[a-z_]+:)", text, re.S)
            user = m.group(1) if m else None
            m = re.search(r"- _DEV_CONTAINERS_BASE_IMAGE=(.*)", text)
            base = m.group(1) if m else None
        answer = {"name": name, "dockerfile": dockerfile, "images": images, "exit": run.returncode, "user": user, "base": base}
        if not features:
            answer["features"] = False
        if args:
            answer["args"] = args
        if target is not None:
            answer["target"] = target
        answers.append(answer)
        print(name, run.returncode, json.dumps(user), flush=True)
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "answers.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"cli": "@devcontainers/cli " + VERSION, "cases": answers}, f, indent=1)
        f.write("\n")
    shutil.rmtree(work)


main(sys.argv[1])
