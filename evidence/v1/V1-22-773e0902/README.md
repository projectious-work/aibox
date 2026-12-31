# V1-22 host run of V1-12 on linux/amd64, commit 773e0902

| Field | Value |
| --- | --- |
| Phase | V1-22 |
| Source commit | `773e0902a94789b2f30d84912135d33ecc7304f4`; product code, Features and examples equal `c53e375e` |
| Target cell | T04: linux/amd64 host, Docker Engine 29.10.2 |
| `aibox` | SHA-256 `94d5029240d41e50b940fb417d11774477a322b0e282ad9a21932464e6b144db`, `go build -trimpath` with Go 1.27.5 |
| Command | `verify-v1-12-host.py --confirm-disposable --aibox AIBOX --output OUT` |
| Start and end (UTC) | 2026-12-31 12:15:18 to 12:17:40, exit 1 |
| Actor | Claude (agent) |
| Disposable host | A cloud container of the same project as the other V1-22 runs of that day. The owner confirmed on 2026-12-31 that the cloud machine is disposable for all V1 runs of that day. |

## Results

| Journey | Result |
| --- | --- |
| J-TH-30, J-TH-32, J-TH-35 | passed |
| J-TH-31, J-TH-36 | all checks passed; incomplete, because some steps need a person or were not made |
| J-TH-33, J-TH-34 | not run: they need a person at a terminal |

The script exits with 1 as long as a step is open. `host-run.json` names every
open step in `missingInputs`. The JSON files are the unchanged output.

A first run at 12:13:23 failed while it built the image, because the machine
could not resolve `snapshot.debian.org`. It is not counted.

## Deviations of the machine from a plain Docker host

- The outgoing traffic passes a gateway that signs TLS again. A wrapper around
  `runc` mounts the CA of the gateway into every container and sets
  `NODE_EXTRA_CA_CERTS`, `UV_NATIVE_TLS` and the HTTPS proxy.
- `snapshot.debian.org` was reachable over HTTPS through the proxy only. A local
  name server and an HTTP relay served it to the image build. apt checked the
  signatures of Debian as usual.
