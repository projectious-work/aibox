---
title: "Your entries stay yours"
description: "What aibox-harness merge never replaces or removes when a content Feature registers or detaches its entries."
weight: 30
---

# Your entries stay yours

## Collisions {#collisions}

A personal entry with the same name is never replaced; removing the Feature's entries never touches personal entries. An entry that you wrote has no marker, so a registration of the same name is skipped with the reason `name_collision`. An entry of another owner is skipped with `foreign_owner`. This holds for every owner name, whether `aibox` or the owner of a third-party Feature.

## Edited entries {#edited-entries}

The marker of a managed entry holds a SHA-256 over the whole entry. When you edit a registered entry, the hash no longer matches and the merge skips it with `user_edited`, on register and on detach. To let the Feature manage the entry again, delete your edited entry and register again.

## Removal {#removal}

Run the Feature's detach call before you remove the Feature from devcontainer.json. The detach call is a merge with an empty source of the owner. It removes only the unedited entries and hooks of that owner. It keeps every personal entry, every entry of another owner, every edited entry and every member that is not an entry, such as a `permissions` member. No permission, allow-list or approval setting is written. aibox never writes AGENTS.md, context/ or other files of a content product, and a merge changes no file other than the native harness files of the included harnesses.

If you removed the Feature without running detach, its entries stay in your files, marked with their owner, and stay valid. Run the merge by hand with an empty source of the owner to remove them.

## Status gap {#status-gap}

inspect does not list the entries of a Feature yet; use the Feature's status call. Inspect reads only the project definition and never a project file, so it cannot show the registered entries and their owner. Listing them needs a later version of the harness state contract (harness-state@v3), which is not part of this release. The status call is the same merge with `--dry-run` and the Feature's own source; it writes nothing.
