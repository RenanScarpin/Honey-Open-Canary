pub mod cowrie;
pub mod db;
pub mod semantic;

pub fn env_or(key: &str, default: &str) -> String {
    std::env::var(key).unwrap_or_else(|_| default.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn env_or_returns_default_when_unset() {
        assert_eq!(env_or("HONEY_TEST_SURELY_UNSET_VAR", "dflt"), "dflt");
    }
}
