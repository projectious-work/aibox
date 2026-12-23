// Locations of the v1 specification material (issue #504). Every contract
// file lives in its feature specification under docs/specs/<slug>/vN/; change only
// this file when one moves. Frozen versions still name their files by the former
// location `spec/` plus `<slug>/vN/...` (MIG-002); `frozenPath()` resolves such a path.
import path from 'node:path';
import {fileURLToPath} from 'node:url';

export const repo = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
export const docs = path.join(repo, 'docs/product/v1');
export const ledger = path.join(repo, 'ledger/v0-parity');
export const examples = path.join(repo, 'examples');
export const scripts = path.join(repo, 'scripts/spec');
export const roadmap = path.join(repo, 'roadmap.yaml');
export const roadmapSchema = path.join(repo, 'roadmap.schema.json');
export const operationCore = path.join(repo, 'docs/specs/operation-core/v1');
export const settingsAndLogging = path.join(repo, 'docs/specs/settings-and-logging/v1');
export const baselineFixtures = path.join(repo, 'evidence/v1/fixtures/baseline');
export const toolCatalog = path.join(repo, 'docs/specs/tool-catalog/v1');
export const nativeStarters = path.join(repo, 'docs/specs/native-starters/v1');
export const workspaceTheme = path.join(repo, 'docs/specs/workspace-theme/v1');
export const workspaceCustomization = path.join(repo, 'docs/specs/workspace-customization/v1');
export const credentialTransfer = path.join(repo, 'docs/specs/credential-transfer/v1');
export const credentialTransferV2 = path.join(repo, 'docs/specs/credential-transfer/v2');
export const environmentLifecycleV1 = path.join(repo, 'docs/specs/environment-lifecycle/v1');
export const environmentLifecycle = path.join(repo, 'docs/specs/environment-lifecycle/v2');
export const environmentLifecycleV4 = path.join(repo, 'docs/specs/environment-lifecycle/v4');
export const harnessStateV1 = path.join(repo, 'docs/specs/harness-state/v1');
export const harnessState = path.join(repo, 'docs/specs/harness-state/v2');
export const operatorInterface = path.join(repo, 'docs/specs/operator-interface/v1');
export const operatorInterfaceV2 = path.join(repo, 'docs/specs/operator-interface/v2');
export const operatorInterfaceV3 = path.join(repo, 'docs/specs/operator-interface/v3');
export const operatorInterfaceV4 = path.join(repo, 'docs/specs/operator-interface/v4');
export const processkitIntegration = path.join(repo, 'docs/specs/processkit-integration/v1');
export const processkitIntegrationV2 = path.join(repo, 'docs/specs/processkit-integration/v2');
export const templates = path.join(repo, 'templates/src');

export function frozenPath(p) {
  const rel = String(p).startsWith('spec/') ? `docs/specs/${String(p).slice('spec/'.length)}` : String(p);
  return path.join(repo, rel);
}
