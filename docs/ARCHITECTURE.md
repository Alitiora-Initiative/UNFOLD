# UNFOLD architecture

- Browser: prompt/file input, workspace renderer, source preview and downloads.
- FastAPI: validation, model orchestration, persistence and ZIP response.
- Gateway: one explicit provider at a time — Hugging Face router or local llama.cpp.
- Models: Qwen4 for materialization, code and vision; Qwen3 Embedding for search.
- Initial storage: SQLite, one shared trusted instance.

Materialization validates prompt and source, checks signatures and size, sends source as untrusted reference data, validates JSON against AppDocument, and saves only after success.

Code Studio asks Qwen4 for source files, validates path/type/size/credential patterns, stores files and returns a ZIP. It never executes generated code inside FastAPI.

Semantic search caches embeddings by content hash and ranks by cosine similarity. If embeddings fail, keyword fallback is reported.

LLM_PROVIDER=hf_router uses HF_TOKEN and a hosted Qwen4 provider route. LLM_PROVIDER=llama_cpp uses QWEN4_BASE_URL, normally http://127.0.0.1:8081/v1. Switching requires explicit configuration and restart.

The GGUF itself has no hosted Inference Provider. Hosted mode calls the base Qwen4 model; local mode downloads the Unsloth quant with llama.cpp.

Future code execution must happen in an isolated worker, never in FastAPI: ephemeral containers, non-root user, no host Docker socket, no production secrets, strict resource limits, restricted network egress and timeouts.


## Qwen4 deployment distinction

Hosted mode calls the base model Qwen/Qwen4-35B-A3B through the Hugging Face Inference Providers router. The local model is the separate GGUF repository unsloth/Qwen4-35B-A3B-GGUF, served by llama.cpp on loopback port 8081. The UD-Q4_K_M quant is approximately 35.2 GB on disk and requires substantial memory. Active parameter count is not the same as total storage or memory.

## Code Studio quality gate

Generated source is never executed by FastAPI. A non-executing quality gate parses Python AST, JSON and TOML, requires README and test/verification files, and rejects obvious placeholders and empty files. Future build/preview workers must be disposable, non-root, isolated from host Docker sockets and production credentials, and constrained by CPU, memory, time and network egress.
