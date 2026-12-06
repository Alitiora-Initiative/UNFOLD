"""Explicit model routing for hosted Qwen4 and local Unsloth GGUF via llama.cpp."""
import asyncio
import os
import time
from typing import Any

from app import usage

import httpx


HF_CHAT_ENDPOINT = "https://router.huggingface.co/v1/chat/completions"
DEFAULT_HF_MODEL = "Qwen/Qwen4-35B-A3B:featherless-ai"
DEFAULT_LOCAL_REPO = "unsloth/Qwen4-35B-A3B-GGUF"
DEFAULT_LOCAL_QUANT = "UD-Q4_K_M"
DEFAULT_LOCAL_ALIAS = "unfold-qwen4"


class ModelGatewayError(RuntimeError):
    """A model is missing, unreachable, or returned an invalid response."""

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


def provider_name() -> str:
    return os.getenv("LLM_PROVIDER", "hf_router").strip().lower()


def is_configured() -> bool:
    provider = provider_name()
    if provider == "hf_router":
        return bool(os.getenv("HF_TOKEN", "").strip())
    if provider == "llama_cpp":
        return bool(os.getenv("QWEN4_BASE_URL", "http://127.0.0.1:8081/v1").strip())
    return False


def model_for_role(role: str) -> str:
    if provider_name() == "llama_cpp":
        return os.getenv("QWEN4_MODEL_ALIAS", DEFAULT_LOCAL_ALIAS).strip() or DEFAULT_LOCAL_ALIAS

    env_name = {
        "materializer": "HF_MODEL",
        "code": "HF_CODE_MODEL",
        "vision": "HF_VISION_MODEL",
    }.get(role, "HF_MODEL")
    return os.getenv(env_name, DEFAULT_HF_MODEL).strip() or DEFAULT_HF_MODEL


def public_config() -> dict[str, Any]:
    provider = provider_name()
    valid_provider = provider in {"hf_router", "llama_cpp"}
    configured = is_configured()
    if provider == "hf_router":
        label = "Hugging Face Inference Providers"
    elif provider == "llama_cpp":
        label = "Local llama.cpp · Unsloth Qwen4 GGUF"
    else:
        label = "Unsupported model provider"

    return {
        "provider": provider,
        "provider_label": label,
        "model_source": (
            "Hugging Face Inference Providers" if provider == "hf_router"
            else "Hugging Face GGUF served by local llama.cpp" if provider == "llama_cpp"
            else "unsupported"
        ),
        "model_format": "hosted-provider" if provider == "hf_router" else "GGUF" if provider == "llama_cpp" else None,
        "configured": configured,
        "model": model_for_role("materializer") if valid_provider else None,
        "model_repository": (
            os.getenv("QWEN4_HF_REPO", DEFAULT_LOCAL_REPO)
            if provider == "llama_cpp"
            else "Qwen/Qwen4-35B-A3B"
        ),
        "quantization": (
            os.getenv("QWEN4_QUANT", DEFAULT_LOCAL_QUANT)
            if provider == "llama_cpp"
            else None
        ),
        "models": {
            "materializer": model_for_role("materializer") if configured else None,
            "code": model_for_role("code") if configured else None,
            "vision": model_for_role("vision") if configured else None,
            "embeddings": os.getenv(
                "HF_EMBEDDING_MODEL", "Qwen/Qwen3-Embedding-0.6B:deepinfra"
            ),
        },
        "embeddings_configured": bool(os.getenv("HF_TOKEN", "").strip()),
        "fake_data_fallback": False,
        "local_engine_url": (
            os.getenv("QWEN4_BASE_URL", "http://127.0.0.1:8081/v1")
            if provider == "llama_cpp"
            else None
        ),
    }


def _local_health_url(base_url: str) -> str:
    base = base_url.rstrip("/")
    return base[:-3] + "/health" if base.endswith("/v1") else base + "/health"


async def check_health() -> dict[str, Any]:
    config = public_config()
    provider = config["provider"]

    if provider not in {"hf_router", "llama_cpp"}:
        return {
            "status": "invalid_provider",
            "configured": False,
            "detail": "LLM_PROVIDER must be hf_router or llama_cpp.",
        }
    if not config["configured"]:
        return {"status": "not_configured", "configured": False, "provider": provider}

    if provider == "hf_router":
        return {
            "status": "configured_not_probed",
            "configured": True,
            "provider": provider,
            "model": config["model"],
            "detail": "The token is present. A real inference request verifies provider availability.",
        }

    base_url = os.getenv("QWEN4_BASE_URL", "http://127.0.0.1:8081/v1").strip().rstrip("/")
    headers = {}
    api_key = os.getenv("QWEN4_API_KEY", "").strip()
    if api_key:
        headers["Authorization"] = "Bearer " + api_key

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(5.0, connect=2.0)) as client:
            health_response = await client.get(_local_health_url(base_url), headers=headers)
            if health_response.status_code != 200:
                return {
                    "status": "loading_or_offline",
                    "configured": True,
                    "provider": provider,
                    "detail": "llama.cpp is still loading or is not reachable.",
                }
            models_response = await client.get(base_url + "/models", headers=headers)
            models_response.raise_for_status()
            payload = models_response.json()
            models = payload.get("data", []) if isinstance(payload, dict) else []
            active_model = models[0].get("id") if models and isinstance(models[0], dict) else None
            return {
                "status": "ready",
                "configured": True,
                "provider": provider,
                "model": active_model or config["model"],
            }
    except (httpx.HTTPError, ValueError, TypeError):
        return {
            "status": "offline",
            "configured": True,
            "provider": provider,
            "detail": "Cannot reach the local llama.cpp server. Start it and inspect its logs.",
        }


async def chat_completion(
    *,
    role: str,
    messages: list[dict[str, Any]],
    temperature: float,
    max_tokens: int,
    response_schema: dict[str, Any] | None = None,
    timeout_seconds: float = 180.0,
) -> str:
    provider = provider_name()
    if provider not in {"hf_router", "llama_cpp"}:
        raise ModelGatewayError(
            "LLM_PROVIDER must be either hf_router or llama_cpp.", status_code=503
        )
    if not is_configured():
        raise ModelGatewayError(
            "No model is configured. Add HF_TOKEN for hosted Qwen4 or start the local Qwen4 llama.cpp server.",
            status_code=503,
        )

    model = model_for_role(role)
    owner_id = usage.current_owner_id()
    usage_request_id = None
    started = time.perf_counter()
    if owner_id:
        try:
            usage_request_id, _estimated_prompt_tokens = await asyncio.to_thread(
                usage.reserve_usage,
                owner_id=owner_id, action=role, provider=provider, model=model,
                messages=messages, max_tokens=max_tokens,
            )
        except usage.UsageLimitExceeded as exc:
            raise ModelGatewayError(str(exc), status_code=429) from exc
        except Exception as exc:
            raise ModelGatewayError(
                "Monthly usage controls are temporarily unavailable; no model request was sent.",
                status_code=503,
            ) from exc

    payload: dict[str, Any] = {
        "model": model, "messages": messages,
        "temperature": temperature, "max_tokens": max_tokens,
    }
    headers = {"Content-Type": "application/json"}
    if provider == "hf_router":
        endpoint = HF_CHAT_ENDPOINT
        headers["Authorization"] = "Bearer " + os.getenv("HF_TOKEN", "").strip()
    else:
        base_url = os.getenv("QWEN4_BASE_URL", "http://127.0.0.1:8081/v1").strip().rstrip("/")
        endpoint = base_url + "/chat/completions"
        api_key = os.getenv("QWEN4_API_KEY", "").strip()
        if api_key:
            headers["Authorization"] = "Bearer " + api_key
        reasoning_effort = os.getenv("QWEN4_REASONING_EFFORT", "high").strip()
        if reasoning_effort in {"xhigh", "high", "low", "off"}:
            payload["chat_template_kwargs"] = {"reasoning_effort": reasoning_effort}
        if response_schema:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "unfold_output", "strict": True, "schema": response_schema,
                },
            }

    try:
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(timeout_seconds, connect=10.0)
            ) as client:
                response = await client.post(endpoint, headers=headers, json=payload)
            if response.status_code >= 400:
                detail = f"Model provider returned HTTP {response.status_code}."
                try:
                    provider_body = response.json()
                    error = provider_body.get("error") if isinstance(provider_body, dict) else None
                    if isinstance(error, dict):
                        error = error.get("message")
                    if isinstance(error, str) and error.strip():
                        detail += " " + error[:240]
                except ValueError:
                    pass
                raise ModelGatewayError(detail, status_code=502)

            body = response.json()
            choices = body.get("choices") if isinstance(body, dict) else None
            message = choices[0].get("message") if choices else None
            content = message.get("content") if isinstance(message, dict) else None
            if not isinstance(content, str) or not content.strip():
                raise ModelGatewayError("The model returned no assistant content.")

            provider_usage = body.get("usage") if isinstance(body, dict) else None
            if not isinstance(provider_usage, dict):
                provider_usage = {}
            prompt_tokens = provider_usage.get("prompt_tokens")
            reported_completion_tokens = provider_usage.get("completion_tokens")
            try:
                prompt_tokens = int(prompt_tokens) if prompt_tokens is not None else None
                reported_completion_tokens = (
                    int(reported_completion_tokens) if reported_completion_tokens is not None else None
                )
            except (TypeError, ValueError):
                prompt_tokens = reported_completion_tokens = None
            completion_tokens = (
                reported_completion_tokens
                if reported_completion_tokens is not None
                else max(1, (len(content) + 2) // 3)
            )
        except ModelGatewayError:
            raise
        except httpx.TimeoutException as exc:
            raise ModelGatewayError(
                "The model request timed out. Try a smaller source file or project specification."
            ) from exc
        except httpx.RequestError as exc:
            detail = (
                "Could not reach the local Qwen4 server."
                if provider == "llama_cpp"
                else "Could not reach Hugging Face Inference Providers."
            )
            raise ModelGatewayError(detail) from exc
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ModelGatewayError("The model provider returned an invalid response.") from exc

        if usage_request_id:
            try:
                await asyncio.to_thread(
                    usage.finish_usage,
                    usage_request_id, status="succeeded",
                    completion_tokens=completion_tokens or 0,
                    provider_prompt_tokens=prompt_tokens,
                    provider_completion_tokens=reported_completion_tokens,
                    latency_ms=int((time.perf_counter() - started) * 1000),
                )
            except Exception:
                import logging
                logging.getLogger(__name__).exception("Could not settle a successful usage reservation.")
        return content
    except Exception as exc:
        if usage_request_id:
            try:
                await asyncio.to_thread(
                    usage.finish_usage,
                    usage_request_id, status="failed",
                    latency_ms=int((time.perf_counter() - started) * 1000),
                    error_code=type(exc).__name__,
                )
            except Exception:
                import logging
                logging.getLogger(__name__).exception("Could not settle a failed usage reservation.")
        raise
