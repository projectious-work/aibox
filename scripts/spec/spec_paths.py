"""Locations of the v1 specification material (issue #504).

Every contract file lives in its feature specification under spec/<slug>/vN/;
change only this file when one moves.
"""
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DOCS = REPO / "docs/product/v1"
LEDGER = REPO / "ledger/v0-parity"
EXAMPLES = REPO / "examples"
SCRIPTS = REPO / "scripts/spec"
ROADMAP = REPO / "roadmap.yaml"
ROADMAP_SCHEMA = REPO / "roadmap.schema.json"
OPERATION_CORE = REPO / "spec/operation-core/v1"
SETTINGS_AND_LOGGING = REPO / "spec/settings-and-logging/v1"
BASELINE_FIXTURES = REPO / "evidence/v1/fixtures/baseline"
TOOL_CATALOG = REPO / "spec/tool-catalog/v1"
NATIVE_STARTERS = REPO / "spec/native-starters/v1"
WORKSPACE_CUSTOMIZATION = REPO / "spec/workspace-customization/v1"
CREDENTIAL_TRANSFER = REPO / "spec/credential-transfer/v1"
CREDENTIAL_TRANSFER_V2 = REPO / "spec/credential-transfer/v2"
ENVIRONMENT_LIFECYCLE_V1 = REPO / "spec/environment-lifecycle/v1"
ENVIRONMENT_LIFECYCLE = REPO / "spec/environment-lifecycle/v2"
HARNESS_STATE_V1 = REPO / "spec/harness-state/v1"
HARNESS_STATE = REPO / "spec/harness-state/v2"
OPERATOR_INTERFACE = REPO / "spec/operator-interface/v1"
OPERATOR_INTERFACE_V2 = REPO / "spec/operator-interface/v2"
OPERATOR_INTERFACE_V3 = REPO / "spec/operator-interface/v3"
OPERATOR_INTERFACE_V4 = REPO / "spec/operator-interface/v4"
PROCESSKIT_INTEGRATION = REPO / "spec/processkit-integration/v1"
AUDIO_BRIDGE = REPO / "spec/audio-bridge/v1"
TERMINAL_WORKSPACE_V2 = REPO / "spec/terminal-workspace/v2"
WORKSPACE_THEME = REPO / "spec/workspace-theme/v1"
DOCS_MATRIX = REPO / "spec/docs-matrix/v1"
TEMPLATES = REPO / "templates/src"
WORKSPACE_PREVIEW = REPO / "spec/workspace-preview/v1"
DOCTOR = REPO / "spec/doctor/v1"
GUIDANCE = REPO / "spec/guidance/v1"
