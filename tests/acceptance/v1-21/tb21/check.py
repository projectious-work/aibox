"""Recording of checks: a case is passed only where at least one check ran and none failed."""

import json

LIMIT = 900


def cut(value, limit=LIMIT):
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    return text if len(text) <= limit else text[:limit] + "...[%d more]" % (len(text) - limit)


class Skip(Exception):
    """A case that cannot run here (for example a missing second binary); never counted as passed."""


class Checks:
    def __init__(self):
        self.items = []

    def check(self, ok, label, detail=None):
        item = {"label": label, "ok": bool(ok)}
        if not ok and detail is not None:
            item["detail"] = cut(detail)
        self.items.append(item)
        return bool(ok)

    def eq(self, actual, expected, label):
        return self.check(actual == expected, label, {"actual": actual, "expected": expected})

    @property
    def failed(self):
        return [i for i in self.items if not i["ok"]]
