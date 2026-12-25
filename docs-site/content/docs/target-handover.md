---
title: "Target handover"
description: "Check a target handover of ainfra before you use one of its targets."
weight: 27
---

# Target handover

[ainfra](https://github.com/projectious-work/ainfra) creates infrastructure and can export a *handover*: a directory that names the places where a workload can be deployed, and the exact run that created them. `aibox target verify` checks such a directory and lists its targets.

You do not need a handover. aibox works with the local Docker engine that your operator policy names, without ainfra.

Keep this order:

1. **Deploy** the infrastructure with ainfra.
2. **Export** the targets of that run: `ainfra target export ./deployments/production --run RUN_ID --to ./handover`.
3. **Verify** the handover where you use it, with aibox.
4. **Use** a target with your own tools, such as SSH. aibox itself cannot use it yet: it refuses an engine on another machine (`remote_runtime_unsupported`).

The ID of the infrastructure run and the request ID of aibox are different. Never use one in place of the other.

## Write a target policy

The policy says whom you trust. Keep it outside the handover, in a file that only you can write:

```yaml
# target-policy.yaml
apiVersion: ainfra.projectious.work/v1
kind: TargetPolicy
deployments: [production]
maximumAge: 720h
signers:
  - name: platform-team
    publicKey: MCowBQYDK2VwAyEAU9B33ULPEvWghMwOPnafhNQvzNqu9UmkRqz6XNdq+8Y=
capabilities: [docker]
```

Get the public key from the producer on a way that you already trust, not together with the handover.

| Field | Meaning |
|---|---|
| `deployments` | The deployments that you accept. |
| `maximumAge` | The oldest handover that you accept, in `m` or `h`. |
| `signers` | Trusted Ed25519 keys. Optional for each: `notBefore`, `notAfter` and `revoked: true`. |
| `threshold` | How many different signers must have signed. The default is 1. |
| `capabilities` | What at least one target must offer: `docker`, `kubernetes`, `podman` or `ssh`. |
| `unsigned: allow` | Accepts a handover without a signature, **also when `signers` are listed**: anybody can delete the signature file. Use it only for tests or on a protected way, and let scripts check that `data.trust` is `signed`. |

This policy is not the [operator policy](lifecycle/approval.md#policy-file) of `--policy`. It has the same format as the policy of `ainfra target verify`, so one file works for both.

## Verify

```sh
aibox target verify ./handover --target-policy ./target-policy.yaml
```

The command needs no ainfra, network, container or credential, and it changes nothing. Scripts should use `--format json`: the human output may shorten a name that looks like an API key to `[redacted]`. In the JSON, `data.targets` holds the targets, `data.infrastructure` the exact run, and `data.signers` the signers that counted.

**A success confirms what the producer recorded.** It does not prove that the infrastructure still exists unchanged, and it gives no permission. Keep `maximumAge` short, because aibox cannot see that a newer run replaced the handover.

A target only *names* its credential and its trust anchor, such as an SSH host key. Get both from the producer on a separate, protected way.

## Refusals

| Code | Exit | Meaning | What to do |
|---|---|---|---|
| `handover_invalid` | 2 | The policy or a file of the handover is invalid, missing or unexpected. | Correct the policy, or get the complete handover again. |
| `handover_untrusted` | 3 | A digest or signature does not satisfy the policy. | Do not use the handover. |
| `handover_deployment_not_allowed` | 3 | The policy does not list the deployment. | Check that you have the right handover, then review the policy. |
| `handover_stale` | 3 | The handover is too old or lies in the future. | Ask the producer for a current one. |
| `handover_capability_missing` | 4 | No target offers a required capability. | Choose another handover. |
| `operation_timeout` | 124 | Reading took longer than `--timeout`. | Check the storage of the files, then try again. |

## Not in this version

aibox does not deploy to a target of a handover and does not work with an engine on another machine. It does not resolve the named credentials and does not check the live infrastructure. There is no MCP tool for a handover: an agent that chooses the policy would decide whom you trust.
