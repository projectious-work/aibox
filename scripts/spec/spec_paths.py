"""Locations of the v1 specification material (issue #504).

Every contract file lives in its feature specification under docs/specs/<slug>/vN/;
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
OPERATION_CORE = REPO / "docs/specs/operation-core/v1"  # the wire schemas; version 2 holds the same
OPERATION_CORE_V2 = REPO / "docs/specs/operation-core/v2"
OPERATION_CORE_V3 = REPO / "docs/specs/operation-core/v3"
SETTINGS_AND_LOGGING = REPO / "docs/specs/settings-and-logging/v1"
SETTINGS_AND_LOGGING_V2 = REPO / "docs/specs/settings-and-logging/v2"
BASELINE_FIXTURES = REPO / "evidence/v1/fixtures/baseline"
TOOL_CATALOG = REPO / "docs/specs/tool-catalog/v1"
NATIVE_STARTERS = REPO / "docs/specs/native-starters/v1"
WORKSPACE_CUSTOMIZATION = REPO / "docs/specs/workspace-customization/v1"
CREDENTIAL_TRANSFER = REPO / "docs/specs/credential-transfer/v1"
CREDENTIAL_TRANSFER_V2 = REPO / "docs/specs/credential-transfer/v2"
CREDENTIAL_TRANSFER_V3 = REPO / "docs/specs/credential-transfer/v3"
ENVIRONMENT_LIFECYCLE_V1 = REPO / "docs/specs/environment-lifecycle/v1"
ENVIRONMENT_LIFECYCLE = REPO / "docs/specs/environment-lifecycle/v2"  # still version 2: the product and operator-interface checks read it
ENVIRONMENT_LIFECYCLE_V3 = REPO / "docs/specs/environment-lifecycle/v3"
ENVIRONMENT_LIFECYCLE_V4 = REPO / "docs/specs/environment-lifecycle/v4"  # what the product implements
ENVIRONMENT_LIFECYCLE_V5 = REPO / "docs/specs/environment-lifecycle/v5"
ENVIRONMENT_LIFECYCLE_V6 = REPO / "docs/specs/environment-lifecycle/v6"  # the current version
HARNESS_STATE_V1 = REPO / "docs/specs/harness-state/v1"
HARNESS_STATE = REPO / "docs/specs/harness-state/v2"
OPERATOR_INTERFACE = REPO / "docs/specs/operator-interface/v1"
OPERATOR_INTERFACE_V2 = REPO / "docs/specs/operator-interface/v2"
OPERATOR_INTERFACE_V3 = REPO / "docs/specs/operator-interface/v3"
OPERATOR_INTERFACE_V4 = REPO / "docs/specs/operator-interface/v4"
OPERATOR_INTERFACE_V5 = REPO / "docs/specs/operator-interface/v5"
OPERATOR_INTERFACE_V6 = REPO / "docs/specs/operator-interface/v6"
OPERATOR_INTERFACE_V7 = REPO / "docs/specs/operator-interface/v7"
TARGET_HANDOVER = REPO / "docs/specs/target-handover/v1"
PROCESSKIT_INTEGRATION = REPO / "docs/specs/processkit-integration/v1"
PROCESSKIT_INTEGRATION_V2 = REPO / "docs/specs/processkit-integration/v2"
AUDIO_BRIDGE = REPO / "docs/specs/audio-bridge/v1"
AUDIO_BRIDGE_V2 = REPO / "docs/specs/audio-bridge/v2"
TERMINAL_WORKSPACE_V2 = REPO / "docs/specs/terminal-workspace/v2"
TERMINAL_WORKSPACE_V3 = REPO / "docs/specs/terminal-workspace/v3"
WORKSPACE_THEME = REPO / "docs/specs/workspace-theme/v1"
DOCS_MATRIX = REPO / "docs/specs/docs-matrix/v1"
TEMPLATES = REPO / "templates/src"
WORKSPACE_PREVIEW_V1 = REPO / "docs/specs/workspace-preview/v1"
WORKSPACE_PREVIEW_V2 = REPO / "docs/specs/workspace-preview/v2"
WORKSPACE_PREVIEW = REPO / "docs/specs/workspace-preview/v3"
DOCTOR_V1 = REPO / "docs/specs/doctor/v1"
DOCTOR_V2 = REPO / "docs/specs/doctor/v2"
DOCTOR = REPO / "docs/specs/doctor/v3"
GUIDANCE_V1 = REPO / "docs/specs/guidance/v1"
GUIDANCE = REPO / "docs/specs/guidance/v2"  # still version 2: the doctor checker reads its grammar; GUIDANCE_V3 is the current version
GUIDANCE_V3 = REPO / "docs/specs/guidance/v3"
HARNESS_SIDEBAR_V1 = REPO / "docs/specs/harness-sidebar/v1"
HARNESS_SIDEBAR_V2 = REPO / "docs/specs/harness-sidebar/v2"
HARNESS_SIDEBAR = HARNESS_SIDEBAR_V2
WORKSPACE_REVIEW_V1 = REPO / "docs/specs/workspace-review/v1"
WORKSPACE_REVIEW_V2 = REPO / "docs/specs/workspace-review/v2"
WORKSPACE_REVIEW_V3 = REPO / "docs/specs/workspace-review/v3"
V0_MIGRATION = REPO / "docs/specs/v0-migration/v2"


def frozen_path(path):
    """Resolve a path as written in a frozen version (``spec/`` plus slug and version: the location before MIG-002) to the file in this repository."""
    p = str(path)
    if p.startswith("spec/"):
        p = "docs/specs/" + p[len("spec/"):]
    return REPO / p
