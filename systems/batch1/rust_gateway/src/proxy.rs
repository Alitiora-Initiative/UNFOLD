use crate::jwt::JwtVerifier;
use crate::limiter::{LimitDecision, TokenBucketLimiter};
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::os::fd::AsRawFd;
use std::sync::{mpsc, Arc, Mutex};
use std::thread;
use std::time::Duration;

const EPOLLIN: u32 = 1;
const EPOLL_CLOEXEC: i32 = 0x80000;
const EPOLL_CTL_ADD: i32 = 1;
const MAX_HEADER_BYTES: usize = 32_768;
const MAX_BODY_BYTES: usize = 1_048_576;
const MAX_RESPONSE_BYTES: usize = 8_388_608;

#[repr(C, packed)]
#[derive(Clone, Copy)]
struct EpollEvent { events: u32, data: u64 }

unsafe extern "C" {
    fn epoll_create1(flags: i32) -> i32;
    fn epoll_ctl(epoll_fd: i32, operation: i32, fd: i32, event: *mut EpollEvent) -> i32;
    fn epoll_wait(epoll_fd: i32, events: *mut EpollEvent, max_events: i32, timeout: i32) -> i32;
    fn close(fd: i32) -> i32;
}

struct Request {
    method: String,
    target: String,
    headers: Vec<(String, String)>,
    body: Vec<u8>,
    bearer: String,
}

fn read_request(stream: &mut TcpStream) -> Result<Request, u16> {
    let mut raw = Vec::with_capacity(8192);
    let mut buffer = [0u8; 4096];
    let header_end;
    loop {
        let count = stream.read(&mut buffer).map_err(|_| 400u16)?;
        if count == 0 { return Err(400); }
        raw.extend_from_slice(&buffer[..count]);
        if raw.len() > MAX_HEADER_BYTES + MAX_BODY_BYTES { return Err(413); }
        if let Some(index) = raw.windows(4).position(|window| window == b"\r\n\r\n") {
            header_end = index + 4;
            break;
        }
        if raw.len() > MAX_HEADER_BYTES { return Err(431); }
    }
    let header_text = std::str::from_utf8(&raw[..header_end - 2]).map_err(|_| 400u16)?;
    let mut lines = header_text.split("\r\n");
    let mut request_line = lines.next().ok_or(400u16)?.split_whitespace();
    let method = request_line.next().ok_or(400u16)?;
    let target = request_line.next().ok_or(400u16)?;
    let version = request_line.next().ok_or(400u16)?;
    if request_line.next().is_some() || version != "HTTP/1.1"
        || !matches!(method, "GET" | "POST" | "PUT" | "PATCH" | "DELETE" | "HEAD" | "OPTIONS")
        || !target.starts_with('/') || target.bytes().any(|byte| byte <= 0x20 || byte == 0x7f)
    { return Err(400); }

    let mut headers = Vec::new();
    let mut content_length = None;
    let mut bearer = None;
    for line in lines {
        if line.is_empty() { continue; }
        let (name, value) = line.split_once(':').ok_or(400u16)?;
        if name.is_empty() || !name.bytes().all(|byte| byte.is_ascii_alphanumeric() || byte == b'-')
            || value.bytes().any(|byte| byte == 0 || byte == b'\r' || byte == b'\n')
        { return Err(400); }
        let value = value.trim().to_string();
        if name.eq_ignore_ascii_case("transfer-encoding") { return Err(400); }
        if name.eq_ignore_ascii_case("content-length") {
            if content_length.is_some() { return Err(400); }
            content_length = Some(value.parse::<usize>().map_err(|_| 400u16)?);
        }
        if name.eq_ignore_ascii_case("authorization") {
            if bearer.is_some() { return Err(400); }
            let token = value.strip_prefix("Bearer ").ok_or(401u16)?;
            if token.is_empty() { return Err(401); }
            bearer = Some(token.to_string());
        }
        headers.push((name.to_string(), value));
        if headers.len() > 100 { return Err(431); }
    }
    let body_len = content_length.unwrap_or(0);
    if body_len > MAX_BODY_BYTES { return Err(413); }
    if body_len == 0 && raw.len() != header_end { return Err(400); }
    let total = header_end.checked_add(body_len).ok_or(413u16)?;
    if raw.len() > total { return Err(400); }
    while raw.len() < total {
        let needed = (total - raw.len()).min(buffer.len());
        let count = stream.read(&mut buffer[..needed]).map_err(|_| 400u16)?;
        if count == 0 { return Err(400); }
        raw.extend_from_slice(&buffer[..count]);
    }
    Ok(Request {
        method: method.to_string(), target: target.to_string(), headers,
        body: raw[header_end..].to_vec(), bearer: bearer.ok_or(401u16)?,
    })
}

fn write_status(stream: &mut TcpStream, status: u16, label: &str) {
    let body = format!("{label}\n");
    let response = format!(
        "HTTP/1.1 {status} {label}\r\nContent-Type: text/plain\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
        body.len()
    );
    let _ = stream.write_all(response.as_bytes());
}

fn handle_connection(
    mut client: TcpStream,
    upstream: SocketAddr,
    verifier: &JwtVerifier,
    limiter: &TokenBucketLimiter,
) {
    let _ = client.set_read_timeout(Some(Duration::from_secs(8)));
    let _ = client.set_write_timeout(Some(Duration::from_secs(8)));
    let request = match read_request(&mut client) {
        Ok(request) => request,
        Err(status) => { write_status(&mut client, status, "Request rejected"); return; }
    };
    let claims = match verifier.verify(&request.bearer) {
        Ok(claims) => claims,
        Err(_) => { write_status(&mut client, 401, "Unauthorized"); return; }
    };
    match limiter.consume(&claims.subject, 1) {
        Ok(LimitDecision::Allowed { .. }) => {}
        Ok(LimitDecision::Denied { retry_after }) => {
            let seconds = retry_after.as_secs().max(1);
            let body = "Rate limit exceeded\n";
            let response = format!(
                "HTTP/1.1 429 Too Many Requests\r\nRetry-After: {seconds}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
                body.len()
            );
            let _ = client.write_all(response.as_bytes());
            return;
        }
        Err(_) => { write_status(&mut client, 503, "Rate limiter unavailable"); return; }
    }

    let mut upstream_stream = match TcpStream::connect_timeout(&upstream, Duration::from_secs(4)) {
        Ok(stream) => stream,
        Err(_) => { write_status(&mut client, 502, "Upstream unavailable"); return; }
    };
    let _ = upstream_stream.set_read_timeout(Some(Duration::from_secs(20)));
    let _ = upstream_stream.set_write_timeout(Some(Duration::from_secs(8)));
    let mut forwarded = format!("{} {} HTTP/1.1\r\nHost: {}\r\n",
        request.method, request.target, upstream);
    for (name, value) in &request.headers {
        if name.eq_ignore_ascii_case("host") || name.eq_ignore_ascii_case("connection")
            || name.eq_ignore_ascii_case("keep-alive") || name.eq_ignore_ascii_case("proxy-connection")
            || name.eq_ignore_ascii_case("upgrade")
        { continue; }
        forwarded.push_str(name);
        forwarded.push_str(": ");
        forwarded.push_str(value);
        forwarded.push_str("\r\n");
    }
    forwarded.push_str("Connection: close\r\n\r\n");
    if upstream_stream.write_all(forwarded.as_bytes()).is_err()
        || upstream_stream.write_all(&request.body).is_err()
    {
        write_status(&mut client, 502, "Upstream write failed");
        return;
    }
    let mut response = Vec::with_capacity(16_384);
    let mut buffer = [0u8; 8192];
    loop {
        match upstream_stream.read(&mut buffer) {
            Ok(0) => break,
            Ok(count) => {
                if response.len().saturating_add(count) > MAX_RESPONSE_BYTES {
                    write_status(&mut client, 502, "Upstream response exceeded limit");
                    return;
                }
                response.extend_from_slice(&buffer[..count]);
            }
            Err(_) => { write_status(&mut client, 502, "Upstream read failed"); return; }
        }
    }
    let _ = client.write_all(&response);
}

pub fn run(
    listen: SocketAddr,
    upstream: SocketAddr,
    verifier: JwtVerifier,
    limiter: TokenBucketLimiter,
) -> Result<(), String> {
    if !listen.ip().is_loopback() || !upstream.ip().is_loopback() {
        return Err("Rust gateway listener and upstream must be loopback; terminate TLS before the gateway".into());
    }
    let listener = TcpListener::bind(listen).map_err(|error| format!("listen failed: {error}"))?;
    listener.set_nonblocking(true).map_err(|error| format!("nonblocking listener failed: {error}"))?;
    let epoll_fd = unsafe { epoll_create1(EPOLL_CLOEXEC) };
    if epoll_fd < 0 { return Err("epoll_create1 failed".into()); }
    let mut listener_event = EpollEvent { events: EPOLLIN, data: 1 };
    if unsafe { epoll_ctl(epoll_fd, EPOLL_CTL_ADD, listener.as_raw_fd(), &mut listener_event) } != 0 {
        unsafe { close(epoll_fd); }
        return Err("epoll_ctl failed for listener".into());
    }

    let verifier = Arc::new(verifier);
    let limiter = Arc::new(limiter);
    let (sender, receiver) = mpsc::sync_channel::<TcpStream>(128);
    let receiver = Arc::new(Mutex::new(receiver));
    for _ in 0..8 {
        let receiver = Arc::clone(&receiver);
        let verifier = Arc::clone(&verifier);
        let limiter = Arc::clone(&limiter);
        thread::Builder::new().name("unfold-gateway-worker".into())
            .spawn(move || loop {
                let stream = match receiver.lock().ok().and_then(|queue| queue.recv().ok()) {
                    Some(stream) => stream,
                    None => break,
                };
                handle_connection(stream, upstream, &verifier, &limiter);
            }).map_err(|error| format!("worker startup failed: {error}"))?;
    }

    let mut events = [EpollEvent { events: 0, data: 0 }; 32];
    loop {
        let count = unsafe { epoll_wait(epoll_fd, events.as_mut_ptr(), events.len() as i32, 1000) };
        if count < 0 { unsafe { close(epoll_fd); } return Err("epoll_wait failed".into()); }
        for index in 0..count as usize {
            let event_data = unsafe { std::ptr::addr_of!(events[index].data).read_unaligned() };
            if event_data != 1 { continue; }
            loop {
                match listener.accept() {
                    Ok((mut stream, _)) => {
                        let _ = stream.set_nodelay(true);
                        match sender.try_send(stream) {
                            Ok(()) => {}
                            Err(mpsc::TrySendError::Full(mut rejected)) => {
                                write_status(&mut rejected, 503, "Gateway queue full");
                            }
                            Err(mpsc::TrySendError::Disconnected(mut rejected)) => {
                                write_status(&mut rejected, 503, "Gateway workers unavailable");
                            }
                        }
                    }
                    Err(error) if error.kind() == std::io::ErrorKind::WouldBlock => break,
                    Err(error) => { unsafe { close(epoll_fd); } return Err(format!("accept failed: {error}")); }
                }
            }
        }
    }
}
