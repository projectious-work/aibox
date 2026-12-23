//! Reading string lists from JSON settings.

use anyhow::Result;

pub(super) fn read_json_string_array(
    object: &serde_json::Map<String, serde_json::Value>,
    key: &str,
) -> Result<Vec<String>> {
    let Some(array) = object.get(key).and_then(|value| value.as_array()) else {
        return Ok(Vec::new());
    };
    array
        .iter()
        .map(|value| {
            value
                .as_str()
                .map(String::from)
                .ok_or_else(|| anyhow::anyhow!("non-string entry in permissions.{key}"))
        })
        .collect()
}
