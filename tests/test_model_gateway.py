from app import llm_client


def test_hosted_qwen4_route_is_explicit_and_does_not_leak_token(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "hf_router")
    monkeypatch.delenv("HF_MODEL", raising=False)
    monkeypatch.delenv("HF_TOKEN", raising=False)
    config = llm_client.public_config()
    assert config["model"] == "Qwen/Qwen4-35B-A3B:featherless-ai"
    assert config["model_source"] == "Hugging Face Inference Providers"
    assert config["model_format"] == "hosted-provider"
    assert "token" not in str(config).lower()


def test_local_route_reports_exact_gguf_source_and_quant(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "llama_cpp")
    monkeypatch.setenv("QWEN4_HF_REPO", "unsloth/Qwen4-35B-A3B-GGUF")
    monkeypatch.setenv("QWEN4_QUANT", "UD-Q4_K_M")
    monkeypatch.setenv("QWEN4_MODEL_ALIAS", "unfold-qwen4")
    config = llm_client.public_config()
    assert config["model_source"] == "Hugging Face GGUF served by local llama.cpp"
    assert config["model_format"] == "GGUF"
    assert config["model_repository"] == "unsloth/Qwen4-35B-A3B-GGUF"
    assert config["quantization"] == "UD-Q4_K_M"
    assert config["model"] == "unfold-qwen4"


def test_unknown_provider_is_not_configured(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "unknown")
    result = llm_client.public_config()
    assert result["configured"] is False
    assert result["model_source"] == "unsupported"


def test_local_health_url_handles_v1_suffix():
    assert llm_client._local_health_url("http://127.0.0.1:8081/v1") == "http://127.0.0.1:8081/health"
