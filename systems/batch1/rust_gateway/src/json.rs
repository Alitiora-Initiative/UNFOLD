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

pub fn parse(input: &[u8]) -> Result<Json, String> {
    if input.len() > 32_768 {
        return Err("JSON document exceeds 32768 bytes".into());
    }
    std::str::from_utf8(input).map_err(|_| "JSON is not valid UTF-8".to_string())?;
    let mut parser = Parser { input, offset: 0 };
    let value = parser.value(0)?;
    parser.space();
    if parser.offset != input.len() {
        return Err("JSON contains trailing bytes".into());
    }
    Ok(value)
}

struct Parser<'a> {
    input: &'a [u8],
    offset: usize,
}

impl Parser<'_> {
    fn space(&mut self) {
        while self.offset < self.input.len()
            && matches!(self.input[self.offset], b' ' | b'\n' | b'\r' | b'\t')
        {
            self.offset += 1;
        }
    }

    fn value(&mut self, depth: usize) -> Result<Json, String> {
        if depth > 16 { return Err("JSON nesting exceeds 16 levels".into()); }
        self.space();
        let byte = *self.input.get(self.offset).ok_or("unexpected end of JSON")?;
        match byte {
            b'n' => { self.literal(b"null")?; Ok(Json::Null) }
            b't' => { self.literal(b"true")?; Ok(Json::Bool(true)) }
            b'f' => { self.literal(b"false")?; Ok(Json::Bool(false)) }
            b'"' => self.string().map(Json::String),
            b'[' => self.array(depth + 1),
            b'{' => self.object(depth + 1),
            b'-' | b'0'..=b'9' => self.number(),
            _ => Err("invalid JSON value".into()),
        }
    }

    fn literal(&mut self, expected: &[u8]) -> Result<(), String> {
        let end = self.offset.checked_add(expected.len()).ok_or("JSON offset overflow")?;
        if self.input.get(self.offset..end) != Some(expected) {
            return Err("invalid JSON literal".into());
        }
        self.offset = end;
        Ok(())
    }

    fn string(&mut self) -> Result<String, String> {
        self.offset += 1;
        let mut output = String::new();
        while self.offset < self.input.len() {
            let byte = self.input[self.offset];
            self.offset += 1;
            match byte {
                b'"' => return Ok(output),
                b'\\' => {
                    let escaped = *self.input.get(self.offset).ok_or("unfinished JSON escape")?;
                    self.offset += 1;
                    match escaped {
                        b'"' => output.push('"'),
                        b'\\' => output.push('\\'),
                        b'/' => output.push('/'),
                        b'b' => output.push('\u{0008}'),
                        b'f' => output.push('\u{000C}'),
                        b'n' => output.push('\n'),
                        b'r' => output.push('\r'),
                        b't' => output.push('\t'),
                        b'u' => {
                            let first = self.hex4()?;
                            let point = if (0xD800..=0xDBFF).contains(&first) {
                                if self.input.get(self.offset..self.offset + 2) != Some(b"\\u") {
                                    return Err("unpaired JSON high surrogate".into());
                                }
                                self.offset += 2;
                                let second = self.hex4()?;
                                if !(0xDC00..=0xDFFF).contains(&second) {
                                    return Err("invalid JSON surrogate pair".into());
                                }
                                0x10000 + (((first - 0xD800) as u32) << 10)
                                    + (second - 0xDC00) as u32
                            } else if (0xDC00..=0xDFFF).contains(&first) {
                                return Err("unpaired JSON low surrogate".into());
                            } else { first as u32 };
                            output.push(char::from_u32(point).ok_or("invalid Unicode scalar")?);
                        }
                        _ => return Err("invalid JSON escape".into()),
                    }
                }
                0x00..=0x1F => return Err("unescaped control byte in JSON string".into()),
                0x20..=0x7F => output.push(byte as char),
                _ => {
                    self.offset -= 1;
                    let tail = std::str::from_utf8(&self.input[self.offset..])
                        .map_err(|_| "invalid UTF-8 in JSON string")?;
                    let ch = tail.chars().next().ok_or("invalid UTF-8 sequence")?;
                    self.offset += ch.len_utf8();
                    output.push(ch);
                }
            }
            if output.len() > 16_384 { return Err("JSON string exceeds 16384 bytes".into()); }
        }
        Err("unterminated JSON string".into())
    }

    fn hex4(&mut self) -> Result<u16, String> {
        let mut value = 0u16;
        for _ in 0..4 {
            let byte = *self.input.get(self.offset).ok_or("short Unicode escape")?;
            self.offset += 1;
            let digit = match byte {
                b'0'..=b'9' => byte - b'0',
                b'a'..=b'f' => byte - b'a' + 10,
                b'A'..=b'F' => byte - b'A' + 10,
                _ => return Err("invalid Unicode escape".into()),
            };
            value = (value << 4) | digit as u16;
        }
        Ok(value)
    }

    fn array(&mut self, depth: usize) -> Result<Json, String> {
        self.offset += 1;
        let mut values = Vec::new();
        self.space();
        if self.input.get(self.offset) == Some(&b']') {
            self.offset += 1;
            return Ok(Json::Array(values));
        }
        loop {
            if values.len() >= 4096 { return Err("JSON array exceeds 4096 items".into()); }
            values.push(self.value(depth)?);
            self.space();
            match self.input.get(self.offset) {
                Some(b',') => self.offset += 1,
                Some(b']') => { self.offset += 1; return Ok(Json::Array(values)); }
                _ => return Err("expected comma or closing array bracket".into()),
            }
        }
    }

    fn object(&mut self, depth: usize) -> Result<Json, String> {
        self.offset += 1;
        let mut values = BTreeMap::new();
        self.space();
        if self.input.get(self.offset) == Some(&b'}') {
            self.offset += 1;
            return Ok(Json::Object(values));
        }
        loop {
            self.space();
            if self.input.get(self.offset) != Some(&b'"') {
                return Err("JSON object key must be a string".into());
            }
            let key = self.string()?;
            self.space();
            if self.input.get(self.offset) != Some(&b':') {
                return Err("expected colon after JSON object key".into());
            }
            self.offset += 1;
            let value = self.value(depth)?;
            if values.insert(key, value).is_some() {
                return Err("duplicate JSON object key".into());
            }
            self.space();
            match self.input.get(self.offset) {
                Some(b',') => self.offset += 1,
                Some(b'}') => { self.offset += 1; return Ok(Json::Object(values)); }
                _ => return Err("expected comma or closing object brace".into()),
            }
        }
    }

    fn number(&mut self) -> Result<Json, String> {
        let start = self.offset;
        while self.offset < self.input.len()
            && matches!(self.input[self.offset], b'0'..=b'9' | b'-' | b'+' | b'.' | b'e' | b'E')
        {
            self.offset += 1;
        }
        let text = std::str::from_utf8(&self.input[start..self.offset])
            .map_err(|_| "invalid JSON number")?;
        let number = text.parse::<f64>().map_err(|_| "invalid JSON number")?;
        if !number.is_finite() { return Err("non-finite JSON number".into()); }
        Ok(Json::Number(number))
    }
}

#[cfg(test)]
mod tests {
    use super::{Json, parse};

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
}
