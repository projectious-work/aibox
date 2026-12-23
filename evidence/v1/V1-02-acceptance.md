# V1-02 theme check and acceptance

Closes item B7 of the
[conformance review](V1-01-V1-02-conformance-review.md). Run on 2026-12-23 in
the documentation build image (Hugo 0.167.0 extended, linux/arm64) with
network access for the Node install. These are local builds, not a phase gate
run and not proof about published pages.

| Point | Value |
|---|---|
| Source commit | `c5b7dc4ab` of branch `chore/v1-01-02-acceptance` (theme commit `1b25aac57`) |
| `lts/v0` commit | `a46343b13a25a26d7480547c018ffe4b2dc43197` (v0.35.9) with the V1-19 port patch |
| Theme on both lines | `brand-theme-hugo-vanilla` v0.4.0 |

| Check | Result |
|---|---|
| `scripts/build-docs.sh` with the empty v1 changelog | exit 0, 232 pages, 197 static files |
| `scripts/make-v1-19-v0-port.sh --check` | port patch current for `a46343b13` |
| `scripts/docs_matrix/tests/test_release_order.py` | 11 tests pass |
| `scripts/docs_matrix/matrix_check.py` (J-DM-11, J-DM-12 as in `scripts/verify-v1-19.sh`) | 39 of 39 checks pass |

A first matrix run passed 36 of 39 checks. It found `../` links in the v0
release notes of v0.35.7 to v0.35.9 that leave the base path, and a test
version of the check that is now a real v0 release. Both are fixed in commit
`c5b7dc4ab`.

Not run: the V1-19 phase gate with its acceptance suite, the same journeys with
no network interface, and the host journey J-DM-30 (browser), which goes to the
combined host session.

The integration owner accepts `docs-matrix@v1` as the specification of V1-02
under the owner's delegated approval of 2026-12-04. The owner may veto.
