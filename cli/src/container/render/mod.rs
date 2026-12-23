//! How aibox.toml is written back with its comments.

mod addons;
mod document;
mod sections;
mod skills;
mod values;

pub(crate) use document::serialize_config_with_comments;
