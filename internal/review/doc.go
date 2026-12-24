// Package review is the core of workspace-review@v3 (V1-18, roadmap "local diff and PR review"): the classifier of tool
// invocations (RV-040), the parsing of remote URLs and the web fallback URLs (RV-060 to RV-065), the credential
// categories (RV-045), the renderer of the generated git, lazygit and gh-dash files (RV-070 to RV-081), the repository
// denylist of `pr fetch` (RV-023), the summaries of a diff and of a repository state (RV-016, RV-017) and the report of
// `aibox-review doctor` (RV-090). The package has no side effect and reads no environment: the helper cmd/aibox-review
// supplies every input. Every function reproduces the golden of docs/specs/workspace-review/v3/fixtures; the reference model
// is scripts/spec/workspace_review_reference.py.
package review
