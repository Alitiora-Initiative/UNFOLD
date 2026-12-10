use crate::sandbox_runner::{ResourceLimits, SandboxExecRequest, SandboxExecResult, SandboxRunner};
use serde::{Deserialize, Serialize};
use serde_json::{Map, Number, Value};
use std::{
    collections::BTreeMap,
    fs,
    path::{Path, PathBuf},
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc,
    },
    time::Instant,
};

const MAX_COMMAND_BYTES: usize = 1024 * 1024;
const MAX_TOKENS: usize = 16_384;
const MAX_ROWS: usize = 250_000;
const BYTECODE_MAGIC: [u8; 4] = *b"UNFB";
const BYTECODE_VERSION: u8 = 1;
const OP_PROCESS_TABLE: u8 = 0x01;
const OP_FILTER: u8 = 0x10;
const OP_SORT: u8 = 0x11;
const OP_SELECT: u8 = 0x12;
const OP_TO_JSON: u8 = 0x13;
const OP_RETURN: u8 = 0xFF;
const KNOWN_COLUMNS: [&str; 4] = ["pid", "name", "cpu", "rss"];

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
        self.execute_with_cancellation(
            workspace,
            source,
            Arc::new(AtomicBool::new(false)),
        )
    }

    pub fn execute_with_cancellation(
        &self,
        workspace: impl AsRef<Path>,
        source: &str,
        cancellation: Arc<AtomicBool>,
    ) -> std::io::Result<ShellResult> {
        if cancellation.load(Ordering::Acquire) {
            return Err(std::io::Error::new(std::io::ErrorKind::Interrupted, "shell command was cancelled"));
        }
        if source.is_empty() || source.len() > MAX_COMMAND_BYTES || source.contains('\0') {
            return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "shell source is empty, oversized or contains NUL"));
        }
        let pipeline = parse_pipeline(source)?;
        let start = Instant::now();
        if is_structured_pipeline(&pipeline) {
            let bytecode = compile_structured_pipeline(&pipeline)?;
            if cancellation.load(Ordering::Acquire) {
                return Err(std::io::Error::new(std::io::ErrorKind::Interrupted, "shell command was cancelled"));
            }
            let output = execute_bytecode(&bytecode)?;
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
            request_id: None,
            runner_profile: Some("default".to_owned()),
            workspace: workspace.as_ref().to_path_buf(),
            executable,
            arguments,
            environment: safe_runtime_environment(),
            limits: self.limits.clone(),
        };
        let result = self.runner.execute_with_cancellation(request, cancellation)?;
        Ok(from_process_result(result))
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

    let typed_where_operator = stages.first()
        .and_then(|stage| stage.words.first())
        .map(String::as_str) == Some("ps")
        && stages.iter().any(|stage| {
            stage.words.first().map(String::as_str) == Some("where")
                && stage.words.get(2).map(String::as_str)
                    .map(|operator| matches!(operator, ">" | ">=" | "<" | "<=" | "==" | "!="))
                    .unwrap_or(false)
        });
    let requires_shell = source.chars().any(|character| matches!(
        character,
        ';' | '&' | '<' | '>' | '$' | '\u{60}' | '(' | ')' | '*' | '?' | '[' | ']' | '{' | '}'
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
            value if value.is_whitespace() => {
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
    if pipeline.requires_shell
        || pipeline.stages.first()
            .and_then(|stage| stage.words.first())
            .map(String::as_str) != Some("ps")
    {
        return false;
    }
    if pipeline.stages[0].words.len() != 1 {
        return false;
    }
    pipeline.stages.iter().skip(1).all(|stage| match stage.words.first().map(String::as_str) {
        Some("where") => stage.words.len() == 4,
        Some("sort") => (2..=3).contains(&stage.words.len()),
        Some("select") => stage.words.len() >= 2,
        Some("to-json") => stage.words.len() == 1,
        _ => false,
    })
}

fn compile_structured_pipeline(pipeline: &Pipeline) -> std::io::Result<Vec<u8>> {
    if !is_structured_pipeline(pipeline) {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "pipeline is not supported by the structured VM"));
    }
    let mut instructions = Vec::new();
    instructions.push(vec![OP_PROCESS_TABLE]);
    for stage in pipeline.stages.iter().skip(1) {
        match stage.words[0].as_str() {
            "where" => {
                let field = stage.words[1].as_bytes();
                let literal = stage.words[3].as_bytes();
                let operator = match stage.words[2].as_str() {
                    ">" => 1, ">=" => 2, "<" => 3, "<=" => 4, "==" => 5, "!=" => 6,
                    _ => return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "unsupported where operator")),
                };
                if field.len() > u16::MAX as usize || literal.len() > u16::MAX as usize {
                    return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "structured filter operand exceeds bytecode limit"));
                }
                let mut instruction = vec![OP_FILTER, operator];
                instruction.extend_from_slice(&(field.len() as u16).to_be_bytes());
                instruction.extend_from_slice(field);
                instruction.extend_from_slice(&(literal.len() as u16).to_be_bytes());
                instruction.extend_from_slice(literal);
                instructions.push(instruction);
            }
            "sort" => {
                let field = stage.words[1].as_bytes();
                if field.len() > u16::MAX as usize {
                    return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "sort field exceeds bytecode limit"));
                }
                let descending = stage.words.get(2).map(String::as_str) == Some("desc");
                let mut instruction = vec![OP_SORT, u8::from(descending)];
                instruction.extend_from_slice(&(field.len() as u16).to_be_bytes());
                instruction.extend_from_slice(field);
                instructions.push(instruction);
            }
            "select" => {
                let columns = &stage.words[1..];
                if columns.len() > u16::MAX as usize {
                    return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "select column count exceeds bytecode limit"));
                }
                let mut instruction = vec![OP_SELECT];
                instruction.extend_from_slice(&(columns.len() as u16).to_be_bytes());
                for column in columns {
                    if column.len() > u16::MAX as usize {
                        return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "select column exceeds bytecode limit"));
                    }
                    instruction.extend_from_slice(&(column.len() as u16).to_be_bytes());
                    instruction.extend_from_slice(column.as_bytes());
                }
                instructions.push(instruction);
            }
            "to-json" => instructions.push(vec![OP_TO_JSON]),
            _ => return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "unsupported structured pipeline opcode")),
        }
    }
    instructions.push(vec![OP_RETURN]);
    if instructions.len() > u16::MAX as usize {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "structured bytecode has too many instructions"));
    }
    let mut bytecode = Vec::new();
    bytecode.extend_from_slice(&BYTECODE_MAGIC);
    bytecode.push(BYTECODE_VERSION);
    bytecode.extend_from_slice(&(instructions.len() as u16).to_be_bytes());
    for instruction in instructions {
        bytecode.extend_from_slice(&instruction);
    }
    if bytecode.len() > MAX_COMMAND_BYTES {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "structured bytecode exceeds size limit"));
    }
    Ok(bytecode)
}

struct BytecodeCursor<'a> {
    bytes: &'a [u8],
    offset: usize,
}

impl<'a> BytecodeCursor<'a> {
    fn new(bytes: &'a [u8]) -> Self {
        Self { bytes, offset: 0 }
    }

    fn take(&mut self, count: usize) -> std::io::Result<&'a [u8]> {
        let end = self.offset.checked_add(count)
            .ok_or_else(|| std::io::Error::new(std::io::ErrorKind::InvalidData, "bytecode offset overflow"))?;
        if end > self.bytes.len() {
            return Err(std::io::Error::new(std::io::ErrorKind::UnexpectedEof, "truncated shell bytecode"));
        }
        let value = &self.bytes[self.offset..end];
        self.offset = end;
        Ok(value)
    }

    fn u8(&mut self) -> std::io::Result<u8> {
        Ok(self.take(1)?[0])
    }

    fn u16(&mut self) -> std::io::Result<u16> {
        Ok(u16::from_be_bytes(self.take(2)?.try_into().expect("two-byte field")))
    }

    fn text(&mut self) -> std::io::Result<String> {
        let len = self.u16()? as usize;
        let bytes = self.take(len)?;
        String::from_utf8(bytes.to_vec())
            .map_err(|error| std::io::Error::new(std::io::ErrorKind::InvalidData, error))
    }
}

fn execute_bytecode(bytes: &[u8]) -> std::io::Result<StructuredOutput> {
    let mut cursor = BytecodeCursor::new(bytes);
    if cursor.take(4)? != BYTECODE_MAGIC {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidData, "invalid shell bytecode magic"));
    }
    if cursor.u8()? != BYTECODE_VERSION {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidData, "unsupported shell bytecode version"));
    }
    let count = cursor.u16()? as usize;
    if count == 0 || count > 4096 {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidData, "invalid shell bytecode instruction count"));
    }
    let mut rows: Option<Vec<Map<String, Value>>> = None;
    let mut columns = KNOWN_COLUMNS.iter().map(|value| (*value).to_owned()).collect::<Vec<_>>();
    let mut output_json = false;
    let mut returned = false;

    for instruction_index in 0..count {
        let opcode = cursor.u8()?;
        if returned {
            return Err(std::io::Error::new(std::io::ErrorKind::InvalidData, "bytecode contains instructions after RETURN"));
        }
        match opcode {
            OP_PROCESS_TABLE if instruction_index == 0 && rows.is_none() => {
                rows = Some(process_table()?);
            }
            OP_FILTER => {
                let row_set = rows.as_mut().ok_or_else(|| std::io::Error::new(std::io::ErrorKind::InvalidData, "FILTER executed before PROCESS_TABLE"))?;
                let operator = cursor.u8()?;
                let field = cursor.text()?;
                let literal = cursor.text()?;
                filter_rows(row_set, &field, operator, &literal)?;
            }
            OP_SORT => {
                let row_set = rows.as_mut().ok_or_else(|| std::io::Error::new(std::io::ErrorKind::InvalidData, "SORT executed before PROCESS_TABLE"))?;
                let descending = cursor.u8()?;
                if descending > 1 {
                    return Err(std::io::Error::new(std::io::ErrorKind::InvalidData, "invalid SORT direction"));
                }
                let field = cursor.text()?;
                sort_rows(row_set, &field, descending == 1)?;
            }
            OP_SELECT => {
                let row_set = rows.as_mut().ok_or_else(|| std::io::Error::new(std::io::ErrorKind::InvalidData, "SELECT executed before PROCESS_TABLE"))?;
                let count = cursor.u16()? as usize;
                if count == 0 || count > KNOWN_COLUMNS.len() {
                    return Err(std::io::Error::new(std::io::ErrorKind::InvalidData, "SELECT column count is outside bounds"));
                }
                let mut selected = Vec::with_capacity(count);
                for _ in 0..count {
                    let field = cursor.text()?;
                    if !KNOWN_COLUMNS.contains(&field.as_str()) || selected.contains(&field) {
                        return Err(std::io::Error::new(std::io::ErrorKind::InvalidData, "SELECT contains an unknown or duplicate column"));
                    }
                    selected.push(field);
                }
                for row in row_set {
                    row.retain(|key, _| selected.iter().any(|column| column == key));
                }
                columns = selected;
            }
            OP_TO_JSON => {
                if rows.is_none() {
                    return Err(std::io::Error::new(std::io::ErrorKind::InvalidData, "TO_JSON executed before PROCESS_TABLE"));
                }
                output_json = true;
            }
            OP_RETURN => {
                if instruction_index + 1 != count || rows.is_none() {
                    return Err(std::io::Error::new(std::io::ErrorKind::InvalidData, "RETURN must be the final opcode and follow PROCESS_TABLE"));
                }
                returned = true;
            }
            _ => return Err(std::io::Error::new(std::io::ErrorKind::InvalidData, "unknown or out-of-order shell bytecode opcode")),
        }
    }
    if !returned || cursor.offset != bytes.len() {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidData, "shell bytecode did not terminate exactly at RETURN"));
    }
    let rows = rows.expect("RETURN validates process table");
    if output_json {
        Ok(StructuredOutput::Json(Value::Array(rows.into_iter().map(Value::Object).collect())))
    } else {
        Ok(StructuredOutput::Table { columns, rows })
    }
}

fn filter_rows(rows: &mut Vec<Map<String, Value>>, field: &str, operator: u8, literal: &str) -> std::io::Result<()> {
    if !KNOWN_COLUMNS.contains(&field) {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, format!("unknown table column: {field}")));
    }
    if !(1..=6).contains(&operator) {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "unsupported bytecode comparison operator"));
    }
    let numeric = literal.parse::<f64>().ok();
    rows.retain(|row| {
        let Some(value) = row.get(field) else { return false };
        match (value, numeric) {
            (Value::Number(number), Some(target)) => number.as_f64().map(|actual| compare_f64(actual, target, operator)).unwrap_or(false),
            (Value::String(actual), _) => compare_str(actual, literal, operator),
            (Value::Bool(actual), _) if operator == 5 => literal.parse::<bool>().map(|target| *actual == target).unwrap_or(false),
            (Value::Bool(actual), _) if operator == 6 => literal.parse::<bool>().map(|target| *actual != target).unwrap_or(false),
            _ => false,
        }
    });
    Ok(())
}

fn compare_f64(left: f64, right: f64, operator: u8) -> bool {
    match operator {
        1 => left > right,
        2 => left >= right,
        3 => left < right,
        4 => left <= right,
        5 => left == right,
        6 => left != right,
        _ => false,
    }
}

fn compare_str(left: &str, right: &str, operator: u8) -> bool {
    match operator {
        1 => left > right,
        2 => left >= right,
        3 => left < right,
        4 => left <= right,
        5 => left == right,
        6 => left != right,
        _ => false,
    }
}

fn sort_rows(rows: &mut [Map<String, Value>], field: &str, descending: bool) -> std::io::Result<()> {
    if !KNOWN_COLUMNS.contains(&field) || rows.iter().any(|row| !row.contains_key(field)) {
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

fn from_process_result(result: SandboxExecResult) -> ShellResult {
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
    fn parser_builds_pipeline_and_bytecode_header_is_binary() {
        let parsed = parse_pipeline("ps | where cpu > 10 | sort rss").expect("pipeline");
        assert_eq!(parsed.stages.len(), 3);
        assert_eq!(parsed.stages[1].words, vec!["where", "cpu", ">", "10"]);
        assert!(is_structured_pipeline(&parsed));
        let bytecode = compile_structured_pipeline(&parsed).expect("bytecode");
        assert_eq!(&bytecode[0..4], b"UNFB");
        assert_eq!(bytecode[4], 1);
    }

    #[test]
    fn tokenizer_preserves_quotes_and_escaped_whitespace() {
        let tokens = tokenize("echo \"hello world\" path\\ with\\ spaces").expect("tokens");
        assert_eq!(tokens, vec![
            Token::Word("echo".into()),
            Token::Word("hello world".into()),
            Token::Word("path with spaces".into()),
        ]);
    }

    #[test]
    fn malformed_quotes_pipes_and_escapes_are_rejected() {
        let dangling_escape = format!("echo {}", char::from(92));
        assert!(parse_pipeline(&dangling_escape).is_err());
        assert!(parse_pipeline("echo |").is_err());
        assert!(parse_pipeline("| echo").is_err());
        assert!(parse_pipeline("echo \"unfinished").is_err());
    }

    #[test]
    fn bytecode_interpreter_rejects_corrupted_opcodes_and_truncation() {
        let pipeline = parse_pipeline("ps | where cpu >= 1 | select pid name | to-json").expect("pipeline");
        let mut bytecode = compile_structured_pipeline(&pipeline).expect("bytecode");
        assert!(execute_bytecode(&bytecode[..bytecode.len() - 1]).is_err());
        bytecode[5] = 0x7F;
        assert!(execute_bytecode(&bytecode).is_err());
    }

    #[test]
    fn cancelled_shell_command_is_rejected_before_workspace_access() {
        let runner = SandboxRunner::new(crate::sandbox_runner::SandboxPolicy::default());
        let vm = ShellVm::new(runner, ResourceLimits::default());
        let cancellation = Arc::new(AtomicBool::new(true));
        let error = vm.execute_with_cancellation(
            "/path/that/does/not/exist",
            "echo must-not-run",
            cancellation,
        ).expect_err("cancelled shell command must not execute");
        assert_eq!(error.kind(), std::io::ErrorKind::Interrupted);
    }

    #[test]
    fn comparison_operators_use_numeric_and_string_ordering() {
        assert!(compare_f64(12.0, 10.0, 1));
        assert!(compare_f64(10.0, 10.0, 2));
        assert!(compare_str("worker", "agent", 1));
        let mut row = Map::new();
        row.insert("cpu".into(), Value::Number(Number::from(12)));
        row.insert("name".into(), Value::String("worker".into()));
        let mut rows = vec![row];
        filter_rows(&mut rows, "cpu", 1, "10").expect("filter");
        assert_eq!(rows.len(), 1);
    }
}
