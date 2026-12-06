# UNFOLD foundation audit

Audit date: 2026-12-06. This is a source review, not an independent penetration test.

## Controls now present

- Central model gateway routes to Hugging Face Inference Providers or local llama.cpp.
- Hosted base Qwen4 is distinguished from the local Unsloth GGUF.
- Model output is untrusted and schema-validated before storage.
- No model means an error rather than a fabricated workspace.
- Image signatures and upload size are checked.
- Generated source is downloadable only and never executed.
- ZIP paths reject traversal, absolute paths, Windows drive paths, environment secret files, private keys and common token-shaped strings.
- UI distinguishes a configured hosted token from a ready local model.
- CI now contains a conditional real Hugging Face inference smoke test on pushes when the repository HF_TOKEN secret is present. The workflow run is the evidence of success; the source audit alone does not prove a successful live call.

## Remaining launch blockers

1. No authentication or per-user data ownership; SQLite is shared per instance.
2. No quotas, rate limits, abuse detection or billing controls.
3. No managed database migrations, backups or tenant isolation.
4. No isolated build/test/preview workers.
5. No full semantic security analysis of generated source.
6. HF smoke test checks one hosted text completion, not every modality or provider.
7. No OCR for scanned PDFs, user retention controls or inference-cost monitoring.
8. No complete end-to-end tests for every model/provider.

## Integrity rules

- Failed model calls must not create saved applications.
- Demo and test fixtures must be labelled and never described as live model output.
- Preserve source facts; explain derived calculations.
- Missing or unavailable service results stay unavailable; do not replace them with invented sample values.
- A connection is labelled ready only after a readiness check.

## Public release gate

Do not launch publicly until authentication, tenant-scoped data, request limits, managed storage, backups, monitoring and sandboxed build workers are implemented and tested.


## Model routing and CI secret findings

- Hosted Qwen4 uses the base model through an explicitly selected Inference Provider.
- The Unsloth GGUF repository is a local model distribution served by llama.cpp, not a hosted Inference Providers endpoint.
- UD-Q4_K_M is about 35.2 GB on disk and needs substantial memory.
- GitHub Actions secrets are not passed to deployed web hosts.
- The CI smoke test is a real inference request and may incur provider charges.

## Additional remaining blockers

- No per-user authentication, tenant isolation, request quotas or abuse controls.
- No isolated build/preview workers; generated code is not executed.
- Static checks do not replace runtime tests, dependency scanning or SAST.
