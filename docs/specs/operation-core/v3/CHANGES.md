# operation-core@v3: changes from v2

One addition: the read operation `verify_target`, whose behaviour, errors and result `target-handover@v1` owns.
One requirement changes: OPC-032 names the operator policy and allows `targetPolicy`. Every request, result and record that is valid under version 2 is valid under version 3.

## Files

| File | Change |
|---|---|
| `requirements.md` | OPC-032; precedence names `@v4` |
| `interfaces.json` | `catalogVersion`, precedence; `operations` and `requests` have `verify_target` |
| `overview.md` | version 3 |
| `schemas/operation-request.schema.json` | `$id`; branch `verify_target` with `directory` and `targetPolicy`, both absolute |
| `schemas/operation-result.schema.json` | `$id`; operation and payload `verify_target`, equal to `data` of `target-handover@v1` |
| `schemas/operation-record.schema.json` | `$id`, `$ref` of the result; `operation` has `verify_target`, because it lists all operations. The operation writes no record. |
| `schemas/operator-policy.schema.json` | `$id`. The operation needs no grant and is not a member of `operations` of a policy. |

## Who has to follow

`target-handover@v1` `schemas/verify-target-result.schema.json` stays the narrower schema of this result: it also binds
each error code to its category, outcome and next action. aibox keeps embedding the schemas of version 1 for the requests over MCP, because the
new operation has no MCP tool, and `contracts.mjs` keeps generating version 1. `target_handover_checks.py` checks that
this version is version 2 plus the changes above.
