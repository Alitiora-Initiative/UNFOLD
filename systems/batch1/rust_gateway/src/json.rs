use std::collections::BTreeMap;

#[derive(Debug, Clone, PartialEq)]
pub enum Json {
    Null,
    Bool(bool),
    Number(f64),
    String(String),
    Array(Vec<Json>),
    Object(BTreeMap<String, Json>),
}

impl Json {
    pub fn get(&self, key: &str) -> Option<&Json> {
        match self {
            Json::Object(values) => values.get(key),
            _ => None,
        }
    }

    pub fn as_str(&self) -> Option<&str> {
        match self { Json::String(value) => Some(value), _ => None }
    }

    pub fn as_i64(&self) -> Option<i64> {
        match self {
            Json::Number(value) if value.is_finite()
                && value.fract() == 0.0
                && *value >= i64::MIN as f64
                && *value <= i64::MAX as f64 => Some(*value as i64),
            _ => None,
        }
    }

    pub fn contains_string(&self, expected: &str) -> bool {
        match self {
            Json::String(value) => value == expected,
            Json::Array(values) => values.iter().any(|value| value.as_str() == Some(expected)),
            _ => false,
        }
    }
}

mod parser;
pub use parser::parse;
