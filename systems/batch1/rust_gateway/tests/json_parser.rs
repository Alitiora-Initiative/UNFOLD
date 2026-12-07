#[cfg(test)]
mod tests {
    use unfold_rust_gateway::json::{parse, Json};

    #[test]
    fn parses_nested_audience_and_unicode() {
        let value = parse(br#"{"aud":["authenticated","api"],"label":"secure \u2713"}"#).unwrap();
        assert!(value.get("aud").unwrap().contains_string("api"));
        assert_eq!(value.get("label").unwrap().as_str(), Some("secure ✓"));
    }

    #[test]
    fn rejects_duplicate_claims_and_trailing_data() {
        assert!(parse(br#"{"sub":"first","sub":"second"}"#).is_err());
        assert!(parse(br#"{"sub":"owner"} false"#).is_err());
    }

    #[test]
    fn rejects_deeply_nested_input() {
        let nested = format!("{}0{}", "[".repeat(18), "]".repeat(18));
        assert!(parse(nested.as_bytes()).is_err());
        assert_eq!(parse(b"null").unwrap(), Json::Null);
    }

    #[test]
    fn rejects_non_json_number_forms() {
        for invalid in [b"01".as_slice(), b"-01", b"+1", b"1.", b".5", b"1e", b"1e+"] {
            assert!(parse(invalid).is_err(), "accepted invalid JSON number: {:?}", invalid);
        }
        assert_eq!(parse(b"-0.25e+2").unwrap(), Json::Number(-25.0));
    }
}
