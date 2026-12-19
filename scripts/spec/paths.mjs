// Locations of the v1 specification material (issue #504). Every contract
// file lives in its feature specification under spec/<slug>/vN/; change only
// this file when one moves.
import path from 'node:path';
import {fileURLToPath} from 'node:url';

export const repo = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
export const docs = path.join(repo, 'docs/product/v1');
export const ledger = path.join(repo, 'ledger/v0-parity');
export const examples = path.join(repo, 'examples');
export const scripts = path.join(repo, 'scripts/spec');
export const roadmap = path.join(repo, 'roadmap.yaml');
export const roadmapSchema = path.join(repo, 'roadmap.schema.json');
export const operationCore = path.join(repo, 'spec/operation-core/v1');
export const settingsAndLogging = path.join(repo, 'spec/settings-and-logging/v1');
export const baselineFixtures = path.join(repo, 'evidence/v1/fixtures/baseline');
export const toolCatalog = path.join(repo, 'spec/tool-catalog/v1');
export const nativeStarters = path.join(repo, 'spec/native-starters/v1');
export const workspaceTheme = path.join(repo, 'spec/workspace-theme/v1');
export const workspaceCustomization = path.join(repo, 'spec/workspace-customization/v1');
export const credentialTransfer = path.join(repo, 'spec/credential-transfer/v1');
export const credentialTransferV2 = path.join(repo, 'spec/credential-transfer/v2');
export const environmentLifecycleV1 = path.join(repo, 'spec/environment-lifecycle/v1');
export const environmentLifecycle = path.join(repo, 'spec/environment-lifecycle/v2');
export const harnessStateV1 = path.join(repo, 'spec/harness-state/v1');
export const harnessState = path.join(repo, 'spec/harness-state/v2');
export const operatorInterface = path.join(repo, 'spec/operator-interface/v1');
export const operatorInterfaceV2 = path.join(repo, 'spec/operator-interface/v2');
export const operatorInterfaceV3 = path.join(repo, 'spec/operator-interface/v3');
export const operatorInterfaceV4 = path.join(repo, 'spec/operator-interface/v4');
export const processkitIntegration = path.join(repo, 'spec/processkit-integration/v1');
export const templates = path.join(repo, 'templates/src');
