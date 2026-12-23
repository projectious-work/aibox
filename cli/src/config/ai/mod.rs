//! Which AI harnesses and providers a project uses.

mod agents;
mod execution;
mod harness;
mod model_provider;
mod section;

pub use agents::AgentsProviderMode;
pub use agents::AgentsSection;
pub use execution::AiExecutionApproval;
pub use execution::AiExecutionFilesystem;
#[cfg(test)]
pub use execution::AiExecutionNetwork;
pub use execution::AiExecutionPolicy;
#[cfg(test)]
pub use execution::AiHarnessExecutionOverride;
pub use harness::AiHarness;
pub use harness::AiProvider;
pub use model_provider::AiModelProvider;
#[cfg(test)]
pub use section::AiHarnessConfig;
pub use section::AiSection;
