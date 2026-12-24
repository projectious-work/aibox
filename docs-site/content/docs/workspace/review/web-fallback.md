---
title: "Web fallback"
description: "aibox-review web prints the URL of a repository, branch, pull request, comparison or commit on GitHub, offline and without a credential; gh --web cannot open a browser in the container."
weight: 30
---

# Web fallback

*Specification: `workspace-review@v3`; Feature `workspace/review` version 1.0.0.*

There is no browser in the workspace, and aibox provides none: it sets no `BROWSER` variable, installs no `xdg-open` shim and has no `aibox-review open`. `gh pr view --web` and `gh auth login` therefore find no browser and say so. `aibox-review web` computes the URL from the configuration of the repository alone and prints it. You open it on the host.

```
aibox-review web --pr 7
aibox-review web --compare main feature/x
aibox-review web --repo
aibox-review web --branch feature/login
aibox-review web --commit 1a2b3c4
```

Each kind gives this URL:

```text
--repo                https://HOST/OWNER/REPO
--branch NAME         https://HOST/OWNER/REPO/tree/NAME
--pr NUMBER           https://HOST/OWNER/REPO/pull/NUMBER
--compare BASE HEAD   https://HOST/OWNER/REPO/compare/BASE...HEAD
--commit SHA          https://HOST/OWNER/REPO/commit/SHA
```

The text form is exactly one line, the URL. `--format json` prints `aibox.review-web/v1` with the host, owner, repo, kind, `url` and `remoteHadCredentials`. The URL is `https` only, with a lower-case host and no userinfo, port, query or fragment; ref segments are percent-encoded per segment with `/` kept; the number is an integer from 1 to 999999999 and a SHA is 7 to 40 lower-case hexadecimal characters. An invalid argument gives `invalid_input` (exit 3) and prints nothing on standard output.

The remote is the one named by `--remote`, else `origin`. Accepted forms: `scheme://[userinfo@]host[:port]/owner/repo[.git]` with the scheme `https`, `http`, `ssh` or `git`, and the scp-like `[user@]host:owner/repo[.git]`. A `file:` URL, a path, a path with other than two segments or a dot segment is refused with `unsupported_remote`. A host is accepted only if it is `github.com`, named in `@powerkit_plugin_forge_github_hosts` or the host of an alias of the Feature option `sshAliases`, and an alias whose host is not in the list is refused with `unsupported_host`.

Where the remote URL carries a credential, the URL printed has none, the warning `remote_url_has_credentials` goes to standard error without the userinfo, and `remoteHadCredentials` is true.

`aibox-review web` makes no network connection, calls neither `gh` nor a browser, and works without `gh`, without gh-dash, without a credential and offline. Every refusal of `dash` names it: `write_not_authorized` and `no_credential` carry the next action `use_web_fallback`. `aibox-review doctor` reports `fallback.available` and, where it is not available, the reason (`not_a_repository`, `no_remote` or `remote_unsupported`).
