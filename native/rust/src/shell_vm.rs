use crate::sandbox_runner::{ResourceLimits, SandboxExecRequest, SandboxExecResult, SandboxRunner};
use serde::{Deserialize, Serialize};
use serde_json::{Map, Number, Value};
use std::{
    collections::BTreeMap,
    fs,
    path::{Path, PathBuf},
    time::Instant,
};

const MAX_COMMAND_BYTES: usize = 1024 * 1024;
const MAX_TOKENS: usize = 16_384;
const MAX_ROWS: usize = 250_000;

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(tag = "kind", content = "value", rename_all = "snake_case")]
pub enum StructuredOutput {
    Text(String),
    Json(Value),
    Table { columns: Vec<String>, rows: Vec<Map<String, Value>> },
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ShellResult {
    pub exit_code: i32,
    pub duration_ms: u64,
    pub output: StructuredOutput,
    pub stderr: String,
    pub used_structured_vm: bool,
}

#[derive(Clone, Debug, Eq, PartialEq)]
enum Token {
    Word(String),
    Pipe,
}

#[derive(Clone, Debug)]
struct Stage {
    words: Vec<String>,
}

#[derive(Clone, Debug)]
struct Pipeline {
    stages: Vec<Stage>,
    requires_shell: bool,
}

pub struct ShellVm {
    runner: SandboxRunner,
    limits: ResourceLimits,
}

impl ShellVm {
    pub fn new(runner: SandboxRunner, limits: ResourceLimits) -> Self {
        Self { runner, limits }
    }

    pub fn execute(&self, workspace: impl AsRef<Path>, source: &str) -> std::io::Result<ShellResult> {
        if source.is_empty() || source.len() > MAX_COMMAND_BYTES || source.contains('\0') {
            return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "shell source is empty, oversized or contains NUL"));
        }
        let pipeline = parse_pipeline(source)?;
        let start = Instant::now();
        if is_structured_pipeline(&pipeline) {
            let output = execute_structured(&pipeline)?;
            return Ok(ShellResult {
                exit_code: 0,
                duration_ms: start.elapsed().as_millis().min(u64::MAX as u128) as u64,
                output,
                stderr: String::new(),
                used_structured_vm: true,
            });
        }

        let (executable, arguments) = native_invocation(&pipeline, source)?;
        let request = SandboxExecRequest {
            workspace: workspace.as_ref().to_path_buf(),
            executable,
            arguments,
            environment: safe_runtime_environment(),
            limits: self.limits.clone(),
        };
        let result = self.runner.execute(request)?;
        Ok(from_process_result(result, start.elapsed().as_millis() as u64))
    }
}

fn parse_pipeline(source: &str) -> std::io::Result<Pipeline> {
    let tokens = tokenize(source)?;
    if tokens.is_empty() {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "shell command has no tokens"));
    }
    let mut stages: Vec<Stage> = Vec::new();
    let mut words = Vec::new();
    for token in tokens {
        match token {
            Token::Word(word) => words.push(word),
            Token::Pipe => {
                if words.is_empty() {
                    return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "shell pipeline contains an empty stage"));
                }
                stages.push(Stage { words: std::mem::take(&mut words) });
            }
        }
    }
    if words.is_empty() {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "shell pipeline ends with an empty stage"));
    }
    stages.push(Stage { words });
    let typed_where_operator = stages.first().and_then(|stage| stage.words.first()).map(String::as_str) == Some("ps")
        && stages.iter().any(|stage| stage.words.first().map(String::as_str) == Some("where")
            && stage.words.get(2).map(String::as_str).map(|operator| matches!(operator, ">" | ">=" | "<" | "<=" | "==" | "!=")).unwrap_or(false));
    let requires_shell = source.chars().any(|character| matches!(
        character, ';' | '&' | '<' | '>' | '
}

fn tokenize(source: &str) -> std::io::Result<Vec<Token>> {
    let mut tokens = Vec::new();
    let mut word = String::new();
    let mut quote: Option<char> = None;
    let mut escaped = false;
    let mut started = false;
    for character in source.chars() {
        if escaped {
            word.push(character);
            escaped = false;
            started = true;
            continue;
        }
        if character == '\\' && quote != Some('\'') {
            escaped = true;
            started = true;
            continue;
        }
        if let Some(active_quote) = quote {
            if character == active_quote {
                quote = None;
            } else {
                word.push(character);
            }
            started = true;
            continue;
        }
        match character {
            '\'' | '"' => {
                quote = Some(character);
                started = true;
            }
            '|' => {
                if started {
                    tokens.push(Token::Word(std::mem::take(&mut word)));
                    started = false;
                }
                tokens.push(Token::Pipe);
            }
            ch if ch.is_whitespace() => {
                if started {
                    tokens.push(Token::Word(std::mem::take(&mut word)));
                    started = false;
                }
            }
            other => {
                word.push(other);
                started = true;
            }
        }
        if tokens.len() > MAX_TOKENS {
            return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "shell command exceeds token limit"));
        }
    }
    if escaped {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "shell command ends with an incomplete escape"));
    }
    if quote.is_some() {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "shell command contains an unterminated quote"));
    }
    if started {
        tokens.push(Token::Word(word));
    }
    if tokens.len() > MAX_TOKENS {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "shell command exceeds token limit"));
    }
    Ok(tokens)
}

fn is_structured_pipeline(pipeline: &Pipeline) -> bool {
    if pipeline.requires_shell || pipeline.stages.first().map(|stage| stage.words.first()).flatten().map(String::as_str) != Some("ps") {
        return false;
    }
    if pipeline.stages[0].words.len() != 1 {
        return false;
    }
    pipeline.stages.iter().skip(1).all(|stage| {
        match stage.words.first().map(String::as_str) {
            Some("where") => stage.words.len() == 4,
            Some("sort") => (2..=3).contains(&stage.words.len()),
            Some("select") => stage.words.len() >= 2,
            Some("to-json") => stage.words.len() == 1,
            _ => false,
        }
    })
}

fn execute_structured(pipeline: &Pipeline) -> std::io::Result<StructuredOutput> {
    let mut rows = process_table()?;
    let mut columns = vec!["pid".to_string(), "name".to_string(), "cpu".to_string(), "rss".to_string()];
    for stage in pipeline.stages.iter().skip(1) {
        match stage.words[0].as_str() {
            "where" => filter_rows(&mut rows, &stage.words[1], &stage.words[2], &stage.words[3])?,
            "sort" => sort_rows(&mut rows, &stage.words[1], stage.words.get(2).map(String::as_str) == Some("desc"))?,
            "select" => {
                let selection = &stage.words[1..];
                for column in selection {
                    if !columns.iter().any(|known| known == column) {
                        return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, format!("unknown table column: {column}")));
                    }
                }
                let selected: Vec<String> = selection.to_vec();
                for row in &mut rows {
                    row.retain(|key, _| selected.iter().any(|column| column == key));
                }
                columns = selected;
            }
            "to-json" => {
                return Ok(StructuredOutput::Json(Value::Array(rows.into_iter().map(Value::Object).collect())));
            }
            _ => return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "unsupported structured pipeline operation")),
        }
    }
    Ok(StructuredOutput::Table { columns, rows })
}

fn filter_rows(rows: &mut Vec<Map<String, Value>>, field: &str, operator: &str, literal: &str) -> std::io::Result<()> {
    if !matches!(operator, ">" | ">=" | "<" | "<=" | "==" | "!=") {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "where supports > >= < <= == !="));
    }
    let numeric = literal.parse::<f64>().ok();
    rows.retain(|row| {
        let Some(value) = row.get(field) else { return false };
        match (value, numeric) {
            (Value::Number(number), Some(target)) => number.as_f64().map(|actual| compare_f64(actual, target, operator)).unwrap_or(false),
            (Value::String(actual), _) => compare_str(actual, literal, operator),
            (Value::Bool(actual), _) if operator == "==" => literal.parse::<bool>().map(|target| *actual == target).unwrap_or(false),
            (Value::Bool(actual), _) if operator == "!=" => literal.parse::<bool>().map(|target| *actual != target).unwrap_or(false),
            _ => false,
        }
    });
    Ok(())
}

fn compare_f64(left: f64, right: f64, operator: &str) -> bool {
    match operator {
        ">" => left > right,
        ">=" => left >= right,
        "<" => left < right,
        "<=" => left <= right,
        "==" => left == right,
        "!=" => left != right,
        _ => false,
    }
}

fn compare_str(left: &str, right: &str, operator: &str) -> bool {
    match operator {
        ">" => left > right,
        ">=" => left >= right,
        "<" => left < right,
        "<=" => left <= right,
        "==" => left == right,
        "!=" => left != right,
        _ => false,
    }
}

fn sort_rows(rows: &mut [Map<String, Value>], field: &str, descending: bool) -> std::io::Result<()> {
    if rows.iter().any(|row| !row.contains_key(field)) {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, format!("unknown sort column: {field}")));
    }
    rows.sort_by(|left, right| {
        let order = match (&left[field], &right[field]) {
            (Value::Number(a), Value::Number(b)) => a.as_f64().partial_cmp(&b.as_f64()).unwrap_or(std::cmp::Ordering::Equal),
            (Value::String(a), Value::String(b)) => a.cmp(b),
            (Value::Bool(a), Value::Bool(b)) => a.cmp(b),
            _ => std::cmp::Ordering::Equal,
        };
        if descending { order.reverse() } else { order }
    });
    Ok(())
}

fn process_table() -> std::io::Result<Vec<Map<String, Value>>> {
    #[cfg(target_os = "linux")]
    { linux_process_table() }
    #[cfg(target_os = "macos")]
    { unix_ps_process_table() }
    #[cfg(windows)]
    { windows_process_table() }
    #[cfg(not(any(target_os = "linux", target_os = "macos", windows)))]
    { Err(std::io::Error::new(std::io::ErrorKind::Unsupported, "process table is unsupported on this operating system")) }
}

#[cfg(target_os = "linux")]
fn linux_process_table() -> std::io::Result<Vec<Map<String, Value>>> {
    let ticks = unsafe { libc::sysconf(libc::_SC_CLK_TCK) } as f64;
    let page_size = unsafe { libc::sysconf(libc::_SC_PAGESIZE) } as u64;
    if !ticks.is_finite() || ticks <= 0.0 || page_size == 0 {
        return Err(std::io::Error::new(std::io::ErrorKind::Unsupported, "host process accounting parameters are unavailable"));
    }
    let mut rows = Vec::new();
    for entry in fs::read_dir("/proc")? {
        let entry = entry?;
        if !entry.file_name().to_string_lossy().bytes().all(|byte| byte.is_ascii_digit()) {
            continue;
        }
        let pid = match entry.file_name().to_string_lossy().parse::<u32>() {
            Ok(pid) => pid,
            Err(_) => continue,
        };
        let stat = match fs::read_to_string(entry.path().join("stat")) {
            Ok(stat) => stat,
            Err(_) => continue,
        };
        let close = match stat.rfind(')') {
            Some(index) => index,
            None => continue,
        };
        let name = stat.get(stat.find('(').unwrap_or(0) + 1..close).unwrap_or("").to_string();
        let fields: Vec<&str> = stat[close + 1..].split_whitespace().collect();
        if fields.len() <= 21 {
            continue;
        }
        let user_ticks = fields[11].parse::<u64>().unwrap_or(0);
        let system_ticks = fields[12].parse::<u64>().unwrap_or(0);
        let resident_pages = fields[21].parse::<u64>().unwrap_or(0);
        let cpu_seconds = (user_ticks.saturating_add(system_ticks)) as f64 / ticks;
        let resident_bytes = resident_pages.saturating_mul(page_size);
        let mut row = Map::new();
        row.insert("pid".into(), Value::Number(pid.into()));
        row.insert("name".into(), Value::String(name));
        row.insert("cpu".into(), number(cpu_seconds)?);
        row.insert("rss".into(), Value::Number(resident_bytes.into()));
        rows.push(row);
        if rows.len() >= MAX_ROWS {
            break;
        }
    }
    Ok(rows)
}

#[cfg(target_os = "macos")]
fn unix_ps_process_table() -> std::io::Result<Vec<Map<String, Value>>> {
    let output = std::process::Command::new("/bin/ps")
        .args(["-axo", "pid=,time=,rss=,comm="])
        .output()?;
    if !output.status.success() {
        return Err(std::io::Error::other("ps failed to enumerate processes"));
    }
    let text = String::from_utf8_lossy(&output.stdout);
    let mut rows = Vec::new();
    for line in text.lines().take(MAX_ROWS) {
        let mut parts = line.trim().splitn(4, char::is_whitespace).filter(|item| !item.is_empty());
        let Some(pid) = parts.next().and_then(|item| item.parse::<u32>().ok()) else { continue };
        let Some(cpu_text) = parts.next() else { continue };
        let Some(rss_kib) = parts.next().and_then(|item| item.parse::<u64>().ok()) else { continue };
        let name = parts.next().unwrap_or("").trim().to_string();
        let cpu = parse_cpu_time(cpu_text)?;
        let mut row = Map::new();
        row.insert("pid".into(), Value::Number(pid.into()));
        row.insert("name".into(), Value::String(name));
        row.insert("cpu".into(), number(cpu)?);
        row.insert("rss".into(), Value::Number(rss_kib.saturating_mul(1024).into()));
        rows.push(row);
    }
    Ok(rows)
}

#[cfg(target_os = "macos")]
fn parse_cpu_time(value: &str) -> std::io::Result<f64> {
    let (days, remainder) = if let Some((days, remainder)) = value.split_once('-') {
        (days.parse::<u64>().unwrap_or(0), remainder)
    } else { (0, value) };
    let pieces: Vec<&str> = remainder.split(':').collect();
    let seconds = match pieces.as_slice() {
        [minutes, seconds] => minutes.parse::<u64>().unwrap_or(0).saturating_mul(60).saturating_add(seconds.parse::<u64>().unwrap_or(0)),
        [hours, minutes, seconds] => hours.parse::<u64>().unwrap_or(0).saturating_mul(3600)
            .saturating_add(minutes.parse::<u64>().unwrap_or(0).saturating_mul(60))
            .saturating_add(seconds.parse::<u64>().unwrap_or(0)),
        _ => return Err(std::io::Error::new(std::io::ErrorKind::InvalidData, "ps returned an invalid CPU duration")),
    };
    Ok(days as f64 * 86_400.0 + seconds as f64)
}

#[cfg(windows)]
fn windows_process_table() -> std::io::Result<Vec<Map<String, Value>>> {
    const SCRIPT: &str = "Get-Process | Select-Object Id,ProcessName,CPU,WorkingSet64 | ConvertTo-Json -Compress";
    let output = std::process::Command::new("powershell.exe")
        .args(["-NoLogo", "-NoProfile", "-NonInteractive", "-Command", SCRIPT])
        .output()?;
    if !output.status.success() {
        return Err(std::io::Error::other("PowerShell process enumeration failed"));
    }
    let value: Value = serde_json::from_slice(&output.stdout)
        .map_err(|error| std::io::Error::new(std::io::ErrorKind::InvalidData, error))?;
    let entries = match value {
        Value::Array(values) => values,
        Value::Object(_) => vec![value],
        _ => return Err(std::io::Error::new(std::io::ErrorKind::InvalidData, "PowerShell returned an invalid process array")),
    };
    let mut rows = Vec::new();
    for process in entries.into_iter().take(MAX_ROWS) {
        let Some(object) = process.as_object() else { continue };
        let pid = object.get("Id").and_then(Value::as_u64).unwrap_or(0);
        let cpu = object.get("CPU").and_then(Value::as_f64).unwrap_or(0.0);
        let rss = object.get("WorkingSet64").and_then(Value::as_u64).unwrap_or(0);
        let name = object.get("ProcessName").and_then(Value::as_str).unwrap_or("").to_string();
        let mut row = Map::new();
        row.insert("pid".into(), Value::Number(pid.into()));
        row.insert("name".into(), Value::String(name));
        row.insert("cpu".into(), number(cpu)?);
        row.insert("rss".into(), Value::Number(rss.into()));
        rows.push(row);
    }
    Ok(rows)
}

fn number(value: f64) -> std::io::Result<Value> {
    Number::from_f64(value).map(Value::Number)
        .ok_or_else(|| std::io::Error::new(std::io::ErrorKind::InvalidData, "process metric is not finite"))
}

fn native_invocation(pipeline: &Pipeline, original: &str) -> std::io::Result<(PathBuf, Vec<String>)> {
    if pipeline.requires_shell || pipeline.stages.len() > 1 {
        return shell_fallback(original);
    }
    let stage = &pipeline.stages[0];
    let program = stage.words.first().ok_or_else(|| std::io::Error::new(std::io::ErrorKind::InvalidInput, "native command is empty"))?;
    let executable = resolve_program(program)?;
    Ok((executable, stage.words.iter().skip(1).cloned().collect()))
}

fn shell_fallback(source: &str) -> std::io::Result<(PathBuf, Vec<String>)> {
    #[cfg(unix)]
    { Ok((PathBuf::from("/bin/sh"), vec!["-c".into(), source.into()])) }
    #[cfg(windows)]
    { Ok((PathBuf::from(std::env::var_os("SystemRoot").unwrap_or_else(|| "C:\\Windows".into())).join("System32").join("cmd.exe"), vec!["/D".into(), "/S".into(), "/C".into(), source.into()])) }
    #[cfg(not(any(unix, windows)))]
    { Err(std::io::Error::new(std::io::ErrorKind::Unsupported, "shell fallback is unsupported on this operating system")) }
}

fn resolve_program(program: &str) -> std::io::Result<PathBuf> {
    let path = Path::new(program);
    if path.is_absolute() || path.components().count() > 1 {
        let candidate = fs::canonicalize(path)?;
        if candidate.is_file() {
            return Ok(candidate);
        }
        return Err(std::io::Error::new(std::io::ErrorKind::NotFound, "native command is not a regular file"));
    }
    let path_value = std::env::var_os("PATH").unwrap_or_default();
    for directory in std::env::split_paths(&path_value) {
        let candidate = directory.join(program);
        if let Ok(metadata) = fs::metadata(&candidate) {
            if metadata.is_file() {
                return fs::canonicalize(candidate);
            }
        }
        #[cfg(windows)]
        for extension in ["exe", "cmd", "bat"] {
            let candidate = directory.join(format!("{program}.{extension}"));
            if fs::metadata(&candidate).map(|metadata| metadata.is_file()).unwrap_or(false) {
                return fs::canonicalize(candidate);
            }
        }
    }
    Err(std::io::Error::new(std::io::ErrorKind::NotFound, format!("command not found on trusted PATH: {program}")))
}

fn safe_runtime_environment() -> BTreeMap<String, String> {
    let mut values = BTreeMap::new();
    for key in ["LANG", "LC_ALL", "TZ"] {
        if let Ok(value) = std::env::var(key) {
            values.insert(key.to_owned(), value);
        }
    }
    values
}

fn from_process_result(result: SandboxExecResult, _duration_ms: u64) -> ShellResult {
    let stdout = result.stdout;
    let output = if let Ok(value) = serde_json::from_str::<Value>(&stdout) {
        StructuredOutput::Json(value)
    } else {
        StructuredOutput::Text(stdout)
    };
    ShellResult {
        exit_code: result.exit_code.unwrap_or(125),
        duration_ms: result.duration_ms,
        output,
        stderr: result.stderr,
        used_structured_vm: false,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parser_builds_pipeline_with_typed_where_operators() {
        let parsed = parse_pipeline("ps | where cpu > 10 | sort rss").expect("pipeline");
        assert_eq!(parsed.stages.len(), 3);
        assert_eq!(parsed.stages[1].words, vec!["where", "cpu", ">", "10"]);
        assert!(is_structured_pipeline(&parsed));
    }

    #[test]
    fn tokenizer_preserves_quoted_arguments_and_escaped_whitespace() {
        let tokens = tokenize("echo \"hello world\" path\\ with\\ spaces").expect("tokens");
        assert_eq!(tokens, vec![
            Token::Word("echo".into()),
            Token::Word("hello world".into()),
            Token::Word("path with spaces".into()),
        ]);
    }

    #[test]
    fn malformed_quotes_pipes_and_escapes_are_rejected() {
        assert!(parse_pipeline("echo \"unfinished").is_err());
        assert!(parse_pipeline("echo |").is_err());
        assert!(parse_pipeline("| echo").is_err());
        assert!(parse_pipeline("echo \\").is_err());
    }

    #[test]
    fn where_uses_numeric_and_string_comparisons() {
        let mut row = Map::new();
        row.insert("cpu".into(), Value::Number(Number::from(12)));
        row.insert("name".into(), Value::String("worker".into()));
        assert!(compare_f64(12.0, 10.0, ">"));
        assert!(compare_str("worker", "worker", "=="));
        let mut rows = vec![row];
        filter_rows(&mut rows, "cpu", ">", "10").expect("filter");
        assert_eq!(rows.len(), 1);
    }

    #[test]
    fn structured_selection_is_deterministic() {
        let pipeline = parse_pipeline("ps | select pid name | to-json").expect("pipeline");
        assert!(is_structured_pipeline(&pipeline));
    }
}
 | '`' | '(' | ')' | '*' | '?' | '[' | ']' | '{' | '}'
    )) && !typed_where_operator;
    Ok(Pipeline { stages, requires_shell })
}

fn tokenize(source: &str) -> std::io::Result<Vec<Token>> {
    let mut tokens = Vec::new();
    let mut word = String::new();
    let mut quote: Option<char> = None;
    let mut escaped = false;
    let mut started = false;
    for character in source.chars() {
        if escaped {
            word.push(character);
            escaped = false;
            started = true;
            continue;
        }
        if character == '\\' && quote != Some('\'') {
            escaped = true;
            started = true;
            continue;
        }
        if let Some(active_quote) = quote {
            if character == active_quote {
                quote = None;
            } else {
                word.push(character);
            }
            started = true;
            continue;
        }
        match character {
            '\'' | '"' => {
                quote = Some(character);
                started = true;
            }
            '|' => {
                if started {
                    tokens.push(Token::Word(std::mem::take(&mut word)));
                    started = false;
                }
                tokens.push(Token::Pipe);
            }
            ch if ch.is_whitespace() => {
                if started {
                    tokens.push(Token::Word(std::mem::take(&mut word)));
                    started = false;
                }
            }
            other => {
                word.push(other);
                started = true;
            }
        }
        if tokens.len() > MAX_TOKENS {
            return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "shell command exceeds token limit"));
        }
    }
    if escaped {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "shell command ends with an incomplete escape"));
    }
    if quote.is_some() {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "shell command contains an unterminated quote"));
    }
    if started {
        tokens.push(Token::Word(word));
    }
    if tokens.len() > MAX_TOKENS {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "shell command exceeds token limit"));
    }
    Ok(tokens)
}

fn is_structured_pipeline(pipeline: &Pipeline) -> bool {
    if pipeline.requires_shell || pipeline.stages.first().map(|stage| stage.words.first()).flatten().map(String::as_str) != Some("ps") {
        return false;
    }
    if pipeline.stages[0].words.len() != 1 {
        return false;
    }
    pipeline.stages.iter().skip(1).all(|stage| {
        match stage.words.first().map(String::as_str) {
            Some("where") => stage.words.len() == 4,
            Some("sort") => (2..=3).contains(&stage.words.len()),
            Some("select") => stage.words.len() >= 2,
            Some("to-json") => stage.words.len() == 1,
            _ => false,
        }
    })
}

fn execute_structured(pipeline: &Pipeline) -> std::io::Result<StructuredOutput> {
    let mut rows = process_table()?;
    let mut columns = vec!["pid".to_string(), "name".to_string(), "cpu".to_string(), "rss".to_string()];
    for stage in pipeline.stages.iter().skip(1) {
        match stage.words[0].as_str() {
            "where" => filter_rows(&mut rows, &stage.words[1], &stage.words[2], &stage.words[3])?,
            "sort" => sort_rows(&mut rows, &stage.words[1], stage.words.get(2).map(String::as_str) == Some("desc"))?,
            "select" => {
                let selection = &stage.words[1..];
                for column in selection {
                    if !columns.iter().any(|known| known == column) {
                        return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, format!("unknown table column: {column}")));
                    }
                }
                let selected: Vec<String> = selection.to_vec();
                for row in &mut rows {
                    row.retain(|key, _| selected.iter().any(|column| column == key));
                }
                columns = selected;
            }
            "to-json" => {
                return Ok(StructuredOutput::Json(Value::Array(rows.into_iter().map(Value::Object).collect())));
            }
            _ => return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "unsupported structured pipeline operation")),
        }
    }
    Ok(StructuredOutput::Table { columns, rows })
}

fn filter_rows(rows: &mut Vec<Map<String, Value>>, field: &str, operator: &str, literal: &str) -> std::io::Result<()> {
    if !matches!(operator, ">" | ">=" | "<" | "<=" | "==" | "!=") {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "where supports > >= < <= == !="));
    }
    let numeric = literal.parse::<f64>().ok();
    rows.retain(|row| {
        let Some(value) = row.get(field) else { return false };
        match (value, numeric) {
            (Value::Number(number), Some(target)) => number.as_f64().map(|actual| compare_f64(actual, target, operator)).unwrap_or(false),
            (Value::String(actual), _) => compare_str(actual, literal, operator),
            (Value::Bool(actual), _) if operator == "==" => literal.parse::<bool>().map(|target| *actual == target).unwrap_or(false),
            (Value::Bool(actual), _) if operator == "!=" => literal.parse::<bool>().map(|target| *actual != target).unwrap_or(false),
            _ => false,
        }
    });
    Ok(())
}

fn compare_f64(left: f64, right: f64, operator: &str) -> bool {
    match operator {
        ">" => left > right,
        ">=" => left >= right,
        "<" => left < right,
        "<=" => left <= right,
        "==" => left == right,
        "!=" => left != right,
        _ => false,
    }
}

fn compare_str(left: &str, right: &str, operator: &str) -> bool {
    match operator {
        ">" => left > right,
        ">=" => left >= right,
        "<" => left < right,
        "<=" => left <= right,
        "==" => left == right,
        "!=" => left != right,
        _ => false,
    }
}

fn sort_rows(rows: &mut [Map<String, Value>], field: &str, descending: bool) -> std::io::Result<()> {
    if rows.iter().any(|row| !row.contains_key(field)) {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, format!("unknown sort column: {field}")));
    }
    rows.sort_by(|left, right| {
        let order = match (&left[field], &right[field]) {
            (Value::Number(a), Value::Number(b)) => a.as_f64().partial_cmp(&b.as_f64()).unwrap_or(std::cmp::Ordering::Equal),
            (Value::String(a), Value::String(b)) => a.cmp(b),
            (Value::Bool(a), Value::Bool(b)) => a.cmp(b),
            _ => std::cmp::Ordering::Equal,
        };
        if descending { order.reverse() } else { order }
    });
    Ok(())
}

fn process_table() -> std::io::Result<Vec<Map<String, Value>>> {
    #[cfg(target_os = "linux")]
    { linux_process_table() }
    #[cfg(target_os = "macos")]
    { unix_ps_process_table() }
    #[cfg(windows)]
    { windows_process_table() }
    #[cfg(not(any(target_os = "linux", target_os = "macos", windows)))]
    { Err(std::io::Error::new(std::io::ErrorKind::Unsupported, "process table is unsupported on this operating system")) }
}

#[cfg(target_os = "linux")]
fn linux_process_table() -> std::io::Result<Vec<Map<String, Value>>> {
    let ticks = 100.0f64;
    let page_size = unsafe { libc::sysconf(libc::_SC_PAGESIZE) } as u64;
    let mut rows = Vec::new();
    for entry in fs::read_dir("/proc")? {
        let entry = entry?;
        if !entry.file_name().to_string_lossy().bytes().all(|byte| byte.is_ascii_digit()) {
            continue;
        }
        let pid = match entry.file_name().to_string_lossy().parse::<u32>() {
            Ok(pid) => pid,
            Err(_) => continue,
        };
        let stat = match fs::read_to_string(entry.path().join("stat")) {
            Ok(stat) => stat,
            Err(_) => continue,
        };
        let close = match stat.rfind(')') {
            Some(index) => index,
            None => continue,
        };
        let name = stat.get(stat.find('(').unwrap_or(0) + 1..close).unwrap_or("").to_string();
        let fields: Vec<&str> = stat[close + 1..].split_whitespace().collect();
        if fields.len() <= 21 {
            continue;
        }
        let user_ticks = fields[11].parse::<u64>().unwrap_or(0);
        let system_ticks = fields[12].parse::<u64>().unwrap_or(0);
        let resident_pages = fields[21].parse::<u64>().unwrap_or(0);
        let cpu_seconds = (user_ticks.saturating_add(system_ticks)) as f64 / ticks;
        let resident_bytes = resident_pages.saturating_mul(page_size);
        let mut row = Map::new();
        row.insert("pid".into(), Value::Number(pid.into()));
        row.insert("name".into(), Value::String(name));
        row.insert("cpu".into(), number(cpu_seconds)?);
        row.insert("rss".into(), Value::Number(resident_bytes.into()));
        rows.push(row);
        if rows.len() >= MAX_ROWS {
            break;
        }
    }
    Ok(rows)
}

#[cfg(target_os = "macos")]
fn unix_ps_process_table() -> std::io::Result<Vec<Map<String, Value>>> {
    let output = std::process::Command::new("/bin/ps")
        .args(["-axo", "pid=,time=,rss=,comm="])
        .output()?;
    if !output.status.success() {
        return Err(std::io::Error::other("ps failed to enumerate processes"));
    }
    let text = String::from_utf8_lossy(&output.stdout);
    let mut rows = Vec::new();
    for line in text.lines().take(MAX_ROWS) {
        let mut parts = line.trim().splitn(4, char::is_whitespace).filter(|item| !item.is_empty());
        let Some(pid) = parts.next().and_then(|item| item.parse::<u32>().ok()) else { continue };
        let Some(cpu_text) = parts.next() else { continue };
        let Some(rss_kib) = parts.next().and_then(|item| item.parse::<u64>().ok()) else { continue };
        let name = parts.next().unwrap_or("").trim().to_string();
        let cpu = parse_cpu_time(cpu_text)?;
        let mut row = Map::new();
        row.insert("pid".into(), Value::Number(pid.into()));
        row.insert("name".into(), Value::String(name));
        row.insert("cpu".into(), number(cpu)?);
        row.insert("rss".into(), Value::Number(rss_kib.saturating_mul(1024).into()));
        rows.push(row);
    }
    Ok(rows)
}

#[cfg(target_os = "macos")]
fn parse_cpu_time(value: &str) -> std::io::Result<f64> {
    let (days, remainder) = if let Some((days, remainder)) = value.split_once('-') {
        (days.parse::<u64>().unwrap_or(0), remainder)
    } else { (0, value) };
    let pieces: Vec<&str> = remainder.split(':').collect();
    let seconds = match pieces.as_slice() {
        [minutes, seconds] => minutes.parse::<u64>().unwrap_or(0).saturating_mul(60).saturating_add(seconds.parse::<u64>().unwrap_or(0)),
        [hours, minutes, seconds] => hours.parse::<u64>().unwrap_or(0).saturating_mul(3600)
            .saturating_add(minutes.parse::<u64>().unwrap_or(0).saturating_mul(60))
            .saturating_add(seconds.parse::<u64>().unwrap_or(0)),
        _ => return Err(std::io::Error::new(std::io::ErrorKind::InvalidData, "ps returned an invalid CPU duration")),
    };
    Ok(days as f64 * 86_400.0 + seconds as f64)
}

#[cfg(windows)]
fn windows_process_table() -> std::io::Result<Vec<Map<String, Value>>> {
    const SCRIPT: &str = "Get-Process | Select-Object Id,ProcessName,CPU,WorkingSet64 | ConvertTo-Json -Compress";
    let output = std::process::Command::new("powershell.exe")
        .args(["-NoLogo", "-NoProfile", "-NonInteractive", "-Command", SCRIPT])
        .output()?;
    if !output.status.success() {
        return Err(std::io::Error::other("PowerShell process enumeration failed"));
    }
    let value: Value = serde_json::from_slice(&output.stdout)
        .map_err(|error| std::io::Error::new(std::io::ErrorKind::InvalidData, error))?;
    let entries = match value {
        Value::Array(values) => values,
        Value::Object(_) => vec![value],
        _ => return Err(std::io::Error::new(std::io::ErrorKind::InvalidData, "PowerShell returned an invalid process array")),
    };
    let mut rows = Vec::new();
    for process in entries.into_iter().take(MAX_ROWS) {
        let Some(object) = process.as_object() else { continue };
        let pid = object.get("Id").and_then(Value::as_u64).unwrap_or(0);
        let cpu = object.get("CPU").and_then(Value::as_f64).unwrap_or(0.0);
        let rss = object.get("WorkingSet64").and_then(Value::as_u64).unwrap_or(0);
        let name = object.get("ProcessName").and_then(Value::as_str).unwrap_or("").to_string();
        let mut row = Map::new();
        row.insert("pid".into(), Value::Number(pid.into()));
        row.insert("name".into(), Value::String(name));
        row.insert("cpu".into(), number(cpu)?);
        row.insert("rss".into(), Value::Number(rss.into()));
        rows.push(row);
    }
    Ok(rows)
}

fn number(value: f64) -> std::io::Result<Value> {
    Number::from_f64(value).map(Value::Number)
        .ok_or_else(|| std::io::Error::new(std::io::ErrorKind::InvalidData, "process metric is not finite"))
}

fn native_invocation(pipeline: &Pipeline, original: &str) -> std::io::Result<(PathBuf, Vec<String>)> {
    if pipeline.requires_shell || pipeline.stages.len() > 1 {
        return shell_fallback(original);
    }
    let stage = &pipeline.stages[0];
    let program = stage.words.first().ok_or_else(|| std::io::Error::new(std::io::ErrorKind::InvalidInput, "native command is empty"))?;
    let executable = resolve_program(program)?;
    Ok((executable, stage.words.iter().skip(1).cloned().collect()))
}

fn shell_fallback(source: &str) -> std::io::Result<(PathBuf, Vec<String>)> {
    #[cfg(unix)]
    { Ok((PathBuf::from("/bin/sh"), vec!["-lc".into(), source.into()])) }
    #[cfg(windows)]
    { Ok((PathBuf::from(std::env::var_os("SystemRoot").unwrap_or_else(|| "C:\\Windows".into())).join("System32").join("cmd.exe"), vec!["/D".into(), "/S".into(), "/C".into(), source.into()])) }
    #[cfg(not(any(unix, windows)))]
    { Err(std::io::Error::new(std::io::ErrorKind::Unsupported, "shell fallback is unsupported on this operating system")) }
}

fn resolve_program(program: &str) -> std::io::Result<PathBuf> {
    let path = Path::new(program);
    if path.is_absolute() || path.components().count() > 1 {
        let candidate = fs::canonicalize(path)?;
        if candidate.is_file() {
            return Ok(candidate);
        }
        return Err(std::io::Error::new(std::io::ErrorKind::NotFound, "native command is not a regular file"));
    }
    let path_value = std::env::var_os("PATH").unwrap_or_default();
    for directory in std::env::split_paths(&path_value) {
        let candidate = directory.join(program);
        if let Ok(metadata) = fs::metadata(&candidate) {
            if metadata.is_file() {
                return fs::canonicalize(candidate);
            }
        }
        #[cfg(windows)]
        for extension in ["exe", "cmd", "bat"] {
            let candidate = directory.join(format!("{program}.{extension}"));
            if fs::metadata(&candidate).map(|metadata| metadata.is_file()).unwrap_or(false) {
                return fs::canonicalize(candidate);
            }
        }
    }
    Err(std::io::Error::new(std::io::ErrorKind::NotFound, format!("command not found on trusted PATH: {program}")))
}

fn safe_runtime_environment() -> BTreeMap<String, String> {
    let mut values = BTreeMap::new();
    for key in ["LANG", "LC_ALL", "TZ"] {
        if let Ok(value) = std::env::var(key) {
            values.insert(key.to_owned(), value);
        }
    }
    values
}

fn from_process_result(result: SandboxExecResult, duration_ms: u64) -> ShellResult {
    let stdout = result.stdout;
    let output = if let Ok(value) = serde_json::from_str::<Value>(&stdout) {
        StructuredOutput::Json(value)
    } else {
        StructuredOutput::Text(stdout)
    };
    ShellResult {
        exit_code: result.exit_code.unwrap_or(125),
        duration_ms: result.duration_ms.max(duration_ms.min(1)),
        output,
        stderr: result.stderr,
        used_structured_vm: false,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parser_builds_pipeline_with_typed_where_operators() {
        let parsed = parse_pipeline("ps | where cpu > 10 | sort rss").expect("pipeline");
        assert_eq!(parsed.stages.len(), 3);
        assert_eq!(parsed.stages[1].words, vec!["where", "cpu", ">", "10"]);
        assert!(is_structured_pipeline(&parsed));
    }

    #[test]
    fn tokenizer_preserves_quoted_arguments_and_escaped_whitespace() {
        let tokens = tokenize("echo \"hello world\" path\\ with\\ spaces").expect("tokens");
        assert_eq!(tokens, vec![
            Token::Word("echo".into()),
            Token::Word("hello world".into()),
            Token::Word("path with spaces".into()),
        ]);
    }

    #[test]
    fn malformed_quotes_pipes_and_escapes_are_rejected() {
        assert!(parse_pipeline("echo \"unfinished").is_err());
        assert!(parse_pipeline("echo |").is_err());
        assert!(parse_pipeline("| echo").is_err());
        assert!(parse_pipeline("echo \\").is_err());
    }

    #[test]
    fn where_uses_numeric_and_string_comparisons() {
        let mut row = Map::new();
        row.insert("cpu".into(), Value::Number(Number::from(12)));
        row.insert("name".into(), Value::String("worker".into()));
        assert!(compare_f64(12.0, 10.0, ">"));
        assert!(compare_str("worker", "worker", "=="));
        let mut rows = vec![row];
        filter_rows(&mut rows, "cpu", ">", "10").expect("filter");
        assert_eq!(rows.len(), 1);
    }

    #[test]
    fn structured_selection_is_deterministic() {
        let pipeline = parse_pipeline("ps | select pid name | to-json").expect("pipeline");
        assert!(is_structured_pipeline(&pipeline));
    }
}
