"""The pinned Dev Container CLI 0.89.0 on a Compose definition with a Feature: the image and the user that it writes,
read with its own line patterns (writtenValues.imageUser.cliReading of environment-lifecycle@v4), and the build file
that it generates (fixtures/cli-generated/compose-override.json, image-user-line-break).

This is the reading of the CLI, not the one of aibox: it decides nothing and refuses nothing, whatever the text holds.
unit/test_recorded.py holds it against every recorded answer of the CLI."""

import re

ADDED_LABEL = "dev_container_auto_added_stage_label"

# ECMAScript without the `u` flag: what \s is, and where ^ with `m` matches
SPACE = "\t\n\x0b\x0c\r \xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
S, NS = "[%s]" % SPACE, "[^%s]" % SPACE
BOL = "(?:\\A|(?<=[\n\r\u2028\u2029]))"
FLAGS = re.IGNORECASE | re.ASCII

SPLIT = re.compile(BOL + r"[\t ]*FROM", FLAGS)
INSTRUCTION = re.compile(BOL + S + r"*(ARG|ENV|USER)" + S + r"+([^" + SPACE + r"=]+)([ =]+(\"(" + NS + r"+)\"|(" + NS +
                         r"+)))?", FLAGS)
STAGE = re.compile(BOL + S + r"*FROM" + S + r"+(--platform=" + NS + r"+" + S + r"+)?(\"?" + NS + r"+\"?)(" + S + r"+AS" +
                   S + r"+(" + NS + r"+))?", FLAGS)
FROM_LINE = re.compile(BOL + S + r"*FROM[^\n\r\u2028\u2029]*", FLAGS)
EXPRESSION = re.compile(r"\$\{?([a-zA-Z0-9_]+)(:(-|\+)([^\}]+))?\}?")
# names that a JavaScript object has without anyone having set them
PROTOTYPE = {"constructor", "hasOwnProperty", "isPrototypeOf", "propertyIsEnumerable", "toLocaleString", "toString",
             "valueOf", "__proto__", "__defineGetter__", "__defineSetter__", "__lookupGetter__", "__lookupSetter__"}


# the platform names, where nothing else gives them a value (the recordings were made on arm64)
PLATFORM = {"BUILDPLATFORM": "linux/arm64", "BUILDOS": "linux", "BUILDARCH": "arm64", "BUILDVARIANT": "",
            "TARGETPLATFORM": "linux/arm64", "TARGETOS": "linux", "TARGETARCH": "arm64", "TARGETVARIANT": ""}


class NoImage(Exception):
    pass


def parts(text):
    starts = [m.start() for m in SPLIT.finditer(text)]
    bounds = [0] + starts + [len(text)]
    chunks = [text[a:b] for a, b in zip(bounds, bounds[1:])]

    def instructions(chunk):
        return [(m.group(1).upper(), m.group(2), m.group(5) if m.group(5) is not None else m.group(6))
                for m in INSTRUCTION.finditer(chunk)]

    preamble = {"from": None, "instructions": instructions(chunks[0])}
    stages = []
    for chunk in chunks[1:]:
        m = STAGE.search(chunk)
        stages.append({"from": (m.group(2).replace('"', ""), m.group(4)) if m else None,
                       "instructions": instructions(chunk)})
    return preamble, stages


class Dockerfile:
    def __init__(self, text, args, env):
        self.preamble, self.stages = parts(text)
        self.args, self.env = args, env
        self.labels = {s["from"][1]: s for s in self.stages if s["from"] and s["from"][1] is not None}

    def find(self, name, stage, before, env):
        """(value, stage, position) of the definition of `name` that counts at this place, else the image's value."""
        arguments, seen = True, []
        while stage not in seen:
            seen.append(stage)
            found = stage["instructions"][:before]
            for i in range(len(found) - 1, -1, -1):
                kind, key, value = found[i]
                if key != name:
                    continue
                if kind == "USER":  # counted as a definition; its value is the one of the image
                    return env.get(name), None, None
                if kind == "ENV":
                    return value, stage, i
                given = None if name in PROTOTYPE else self.args.get(name, value)
                if arguments and isinstance(given, str):
                    return given, stage, i
            if not stage["from"]:
                return env.get(name), None, None
            image = self.expand(stage["from"][0], self.preamble, len(self.preamble["instructions"]), {})
            stage = self.labels.get(image, self.preamble)
            arguments, before = stage is self.preamble, None
        return None, None, None

    def expand(self, text, stage, before, env, depth=0):
        def one(m):
            name, operator, word = m.group(1), m.group(3), m.group(4)
            value = None
            if depth < 20:
                value, at, position = self.find(name, stage, before, env)
                if value is not None and at is not None:
                    value = self.expand(value, at, position, env, depth + 1)
            value = value or ""
            if m.group(2) is not None and (value == "") == (operator == "-"):
                value = re.sub("^['\"]|['\"]$", "", word)
            elif operator == "+":
                value = ""
            return value

        return EXPRESSION.sub(one, text)

    def start(self, target):
        if target is not None:
            return self.labels.get(target)
        return self.stages[-1] if self.stages else None

    def image(self, target):
        stage, seen = self.start(target), []
        while stage and stage["from"] and stage not in seen:
            seen.append(stage)
            name = self.expand(stage["from"][0], self.preamble, len(self.preamble["instructions"]), {})
            if name not in self.labels:
                return name
            stage = self.labels[name]
        return None

    def user(self, target, env):
        stage, seen = self.start(target), []
        while stage and stage not in seen:
            seen.append(stage)
            found = stage["instructions"]
            for i in range(len(found) - 1, -1, -1):
                if found[i][0] == "USER":
                    return self.expand(found[i][1], stage, i, env)
            if not stage["from"]:
                break
            stage = self.labels.get(self.expand(stage["from"][0], self.preamble, len(self.preamble["instructions"]),
                                                env))
        return None


def written(text, images, args=None, target=None):
    """(user, base stage) that the CLI writes for a primary service with `build`; NoImage where it fails."""
    d = Dockerfile(text, args or {}, {})
    if d.start(target) is None:
        return "root", target if target is not None else ADDED_LABEL
    name = d.image(target)
    if name not in images:
        raise NoImage("no image %r" % name)
    config = images[name]
    env = dict(PLATFORM)
    env.update(e.split("=", 1) for e in config.get("env", []) if "=" in e)
    user = d.user(target, env) or config.get("user") or "root"
    return user, target if target is not None else base_label(text)


VERSION = re.compile(BOL + S + r"*(version:[^\n\r\u2028\u2029]*)")


def version_line(text):
    """The line of the first Compose file that the CLI copies to the head of the files that it generates."""
    m = VERSION.search(text)
    return m.group(1) if m else ""


def base_label(text):
    """The label of the last line that looks like a FROM, else the one that the CLI adds."""
    lines = FROM_LINE.findall(text)
    last = STAGE.search(lines[-1]) if lines else None
    return last.group(4) if last and last.group(4) else ADDED_LABEL


CACHE = "/tmp/devcontainercli"
CONTENT = CACHE + "/container-features/0.89.0-0"
ENTRYPOINT = r'''["/bin/sh", "-c", "echo Container started\n
trap \"exit 0\" 15\n
\n
exec \"$$@\"\n
while sleep 1 & wait $$!; do :; done", "-"]'''


def build_file(service, base, user=None, target=False, image_only=False):
    """The generated build override, with or without Features (recorded/generated.json): the values unquoted.
    `user` is given with Features only; `target` says that the definition names build.target, which the file does not
    repeat: it names the CLI's own stage, and the target is the base."""
    lines = ["services:", "  %s:" % service]
    lines += ["    image: vsc-demo-0000"] if image_only else []
    lines += ["    build:", "      dockerfile: %s/Dockerfile-with-features" % CONTENT]
    lines += ["      target: dev_containers_target_stage"] if target else []
    lines += ["      context: %s/empty-folder" % CACHE] if image_only else []
    lines += ["      args:", "        - BUILDKIT_INLINE_CACHE=1", "        - _DEV_CONTAINERS_BASE_IMAGE=%s" % base]
    if user is not None:
        lines += ["        - _DEV_CONTAINERS_IMAGE_USER=%s" % user,
                  "        - _DEV_CONTAINERS_FEATURE_CONTENT_SOURCE=dev_container_feature_content_temp",
                  "      additional_contexts:", "        - dev_containers_feature_content_source=%s" % CONTENT]
    return "\n".join(lines) + "\n\n"


def override_file(version, service, root, image_based, init, user, environment, cap_add, security_opt, volumes, named):
    """The override of `up` (recorded/generated.json and fixtures/cli-generated/compose-override.json): the service
    name and the labels in single quotes, the other values unquoted. `named` are the sources of the volume mounts."""
    lines = ([version, ""] if version else []) + ["services:", "  '%s':" % service, "    entrypoint: " + ENTRYPOINT,
                                                  "    command: [\"sh\"]"]
    lines += ["    init: true"] if init else []
    lines += ["    user: %s" % user] if user else []
    for key, items in (("environment", ["'%s'" % e for e in environment]), ("cap_add", cap_add),
                       ("security_opt", security_opt)):
        if items:
            lines += ["    %s:" % key] + ["      - %s" % i for i in items]
    lines += ["    labels:", "      - 'devcontainer.local_folder=%s'" % root,
              "      - 'devcontainer.config_file=%s/.devcontainer/devcontainer.json'" % root]
    lines += ["      - 'devcontainer.metadata=[]'"] if image_based else []
    if volumes:
        lines += ["    volumes:"] + ["      - %s" % v for v in volumes]
    if named:
        lines += ["volumes:", "  "] + ["  %s:" % n for n in named]
    return "\n".join(lines) + "\n"


# what compose-go takes for a line end, and what a plain YAML scalar may not hold without becoming something else
BREAKS = re.compile("[\n\r\x85\u2028\u2029]")
STRUCTURE = re.compile(r"^[\[\]{}&*!|>'\"%@`]|:([ \t]|$)|[ \t]#")


def unexplained(values):
    """The values of a generated file that bring lines or keys of their own."""
    return [v for v in values if BREAKS.search(str(v)) or STRUCTURE.search(str(v))]
