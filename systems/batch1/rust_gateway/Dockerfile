FROM rust:1.100.1-bookworm AS build
RUN apt-get update \
    && apt-get install -y --no-install-recommends libssl-dev pkg-config \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /build
COPY systems/batch1/rust_gateway/Cargo.toml Cargo.toml
COPY systems/batch1/rust_gateway/Cargo.lock Cargo.lock
COPY systems/batch1/rust_gateway/src src
RUN cargo test --locked \
    && cargo build --release --locked

FROM debian:bookworm-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates libssl3 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /build/target/release/unfold-rust-gateway /usr/local/bin/unfold-rust-gateway
USER 65534:65534
ENTRYPOINT ["/usr/local/bin/unfold-rust-gateway"]
