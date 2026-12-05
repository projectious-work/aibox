# V1-08 build, start, stop and remove exact environments

V1-08 implements the frozen specification `environment-lifecycle@v1`
([`spec/environment-lifecycle/v1/`](../spec/environment-lifecycle/v1/)).
Implementation pull requests carry `Spec: environment-lifecycle@v1` and never
change `spec/`. Other sections of this note are added by the other work
packages of the implementation track.

## Implementation readings

Where the frozen requirement text and a fixture or golden disagree, the
requirement text wins (integration-owner decision). Each case is a reading. The
tests in `internal/lifecycle/definition_test.go` carry the deviating outcome
under the reading ID.

| Reading | Requirement | Fixture | Decision |
|---|---|---|---|
| R-LC-334-duplicate-key | LC-334, LC-335 | `compose-parent-bind`, `compose-workspace-bind` | Both files repeat the `volumes:` key of the service `app`. Compose rejects a duplicate key, so aibox refuses the file with `unsupported_definition` (reason: the document repeats a key). The goldens (`bind_mount:sensitive` and `bind_mount:ordinary` with the named volume) are a spec defect. The bind classification itself is tested with a single `volumes:` key (`..:/workspaces/x` ordinary, `../..:/p` sensitive). |
| R-LC-075-hook-listed | LC-075 | `compose-host-hook` | The golden has `hostHooks: []`. LC-075 says `inspect_environment` lists the hook in `data.declared.hostHooks`, and LC-334 applies the same to a Compose definition: the list is `["initializeCommand"]`. |
| R-LC-335-golden-subset | LC-074, LC-335 | `compose-sensitive`, `compose-privileged`, `compose-host-network`, `compose-devices`, `compose-host-hook` | The goldens list only the refusing entry. The full classification also holds the ordinary `named_volume_mount` of the home volume of `app`. The test requires the golden entries to be a subset. |
| R-LC-335-env-auth-name | LC-335, `compose.classification.map` (environment) | `compose` | `compose.local.yaml` sets `POSTGRES_HOST_AUTH_METHOD`. The name matches the `auth` rule of `envRules`, so `db/container_env:sensitive` is classified and `build` needs approval (`not_authorized` without `--yes`). The golden (no entry, `succeeded` without flags) disagrees. **Open for the integration owner:** the acceptance scenario for `compose` either needs approval or the fixture needs a different variable. |
| R-LC-335-merge-key-golden | LC-335 | `compose-merge-key` | The golden has `app/named_volume_mount:ordinary`, but neither the merged `x-base` nor `app` declares a `volumes` entry (the top-level `volumes:` is not a mount of a service). The classification is empty and `build` needs no approval. |
| R-LC-335-order | LC-335 | `compose` (golden order `db`, `app`) | The classification is ordered by service name, then kind, then target (devcontainer.json entries, with no service, first); entries that tie keep document order. The status summary lists each distinct `<service>/<kind>:<class>` once (`compose-env-secret` has two `container_env:sensitive` entries and one string). |
| R-LC-332-env-order | LC-332 against `compose.inputSet.order` | none | `compose.inputSet.order` puts the root `.env` before the `.env` of the first Compose file's directory; LC-332 says the reverse. LC-332 wins: the `.env` of the first file's directory, then the root `.env`. The `.env` files are in the digest only where they exist. |
| R-LC-332-base-files | LC-070, LC-332 | none | The Compose input set extends the native set (LC-070): the configuration file, the lockfile and the build files of `devcontainer.json` come first, then the Compose files in the order of LC-332. The digest uses `HashOrderedInputManifest` for a Compose definition and `HashInputManifest` (sorted) for a native one. `env_file` files are ordered by service name, then listed order, then by file for the same service; build inputs (Dockerfile resolved against the context, then the files directly in the context) by service name. |
| R-LC-334-top-keys | LC-334, `compose.inspectedKeys.top` | none | A top-level key other than `services`, `volumes`, `networks`, `secrets`, `configs`, `name` and `x-*` is refused (for example the obsolete `version`). `x-*` extension keys are accepted at the top level and in a service, and ignored. Nothing else is accepted in `build`. |
| R-LC-335-mapping | `compose.classification.map` | none | `cap_add`, `security_opt` and `devices` give one `privileged` entry per item. A named volume whose top-level definition has `driver_opts` or a driver other than `local` is classified `named_volume_mount:sensitive` (it can bind a host path). A service `secrets` or `configs` reference to a definition with `file` is `bind_mount:sensitive`, with `environment` `container_env:sensitive`, otherwise `not_inspected`. A mount type other than bind, volume or tmpfs is `not_inspected`. A `profiles` list on the primary service is refused (aibox passes no `--profile`). |
| R-LC-074-order | LC-074, LC-075 | none | Where a definition holds both a refused kind and a host hook, `Gate` refuses with `sensitive_request_refused` first (LC-074 comes first). |
