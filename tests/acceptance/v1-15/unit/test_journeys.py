"""Mutation tests: the correct fake product passes every offline journey; each seeded defect fails the journey that owns it."""
import shutil
import tempfile
import unittest
from pathlib import Path

from unit import overlay
from unit import support

CLASS = {}


def setUpModule():
    CLASS["root"] = Path(tempfile.mkdtemp(prefix="v115-unit-"))
    CLASS["repo"] = overlay.build(CLASS["root"])
    CLASS["n"] = 0


def tearDownModule():
    shutil.rmtree(CLASS["root"], ignore_errors=True)


def run(mutations=(), journeys=(), repo=None, product=True):
    CLASS["n"] += 1
    r = repo or CLASS["repo"]
    return support.run_suite(CLASS["root"] / f"run{CLASS['n']}", r, mutations, journeys, tools=overlay.tools_dir(r), product=product)


class Correct(unittest.TestCase):
    def test_all_journeys_pass(self):
        code, summary, ev, cp = run()
        self.assertEqual(support.failed_journeys(summary), [], cp.stdout[-3000:])
        self.assertEqual(code, 0)

    def test_no_product_is_missing_input(self):
        code, summary, ev, cp = run(product=False)
        self.assertEqual(code, 1)
        self.assertIn("missing input", cp.stderr + cp.stdout)
        self.assertIn("J-PK-04", support.failed_journeys(summary))


MUTATIONS = {
    "inspect_differs": "J-PK-02", "inspect_adds_member": "J-PK-02", "inspect_adds_processkit": "J-PK-02",
    "mcp_differs": "J-PK-02", "mcp_tool_processkit": "J-PK-02",
    "help_names_processkit": "J-PK-02", "has_processkit_command": "J-PK-02",
    "guide_missing": "J-PK-05",
    "merge_replaces_personal": "J-PK-04", "detach_removes_personal": "J-PK-04", "detach_removes_edited": "J-PK-04",
    "merge_adds_permissions": "J-PK-04", "merge_writes_env_value": "J-PK-04", "merge_drops_permissions": "J-PK-04",
    "merge_rewrites_unchanged": "J-PK-04", "merge_writes_unselected": "J-PK-04", "merge_writes_agents": "J-PK-04",
    "merge_writes_cursor": "J-PK-04", "merge_writes_extra_file": "J-PK-04", "status_writes": "J-PK-04",
    "merge_rejects_owner": "J-PK-04",
}


def _make(mut, jid):
    def t(self):
        code, summary, ev, cp = run([mut], [jid])
        self.assertIn(jid, support.failed_journeys(summary), f"{mut} did not fail {jid}")
        self.assertEqual(code, 1)
    return t


class Mutations(unittest.TestCase):
    pass


for _m, _j in MUTATIONS.items():
    setattr(Mutations, f"test_{_m}", _make(_m, _j))


class OverlayMutations(unittest.TestCase):
    def mutated(self, rel, fn=None, add=None):
        CLASS["n"] += 1
        d = overlay.clone(CLASS["repo"], CLASS["root"] / f"clone{CLASS['n']}")
        if add:
            overlay.add_file(d, *add)
        else:
            overlay.mutate(d, rel, fn)
        return d

    def fails(self, jid, repo):
        code, summary, ev, cp = run(journeys=[jid], repo=repo)
        self.assertIn(jid, support.failed_journeys(summary), cp.stdout[-2000:])

    def test_pkfix_script_changed(self):
        self.fails("J-PK-03", self.mutated("docs/specs/processkit-integration/v1/fixtures/project/.devcontainer/pkfix/pkfix-merge.sh", lambda t: t.replace("postcreate", "postcreat3", 1)))

    def test_golden_changed(self):
        self.fails("J-PK-01", self.mutated("docs/specs/processkit-integration/v1/fixtures/project/.devcontainer/pkfix/managed-entries.json", lambda t: t.replace("pkfix-beta", "pkfix-betx", 1)))

    def test_processkit_source_file(self):
        self.fails("J-PK-02", self.mutated(None, add=("internal/foo/processkit.go", "package foo\n")))

    def test_guide_anchor_missing(self):
        self.fails("J-PK-05", self.mutated("docs-site/content/docs/guides/processkit.md", lambda t: t.replace("{#pin}", "{#pinn}", 1)))

    def test_roadmap_changed(self):
        self.fails("J-PK-05", self.mutated("roadmap.yaml", lambda t: t.replace("Support third-party content Features", "Support content Features", 1)))


if __name__ == "__main__":
    unittest.main()
