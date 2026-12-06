"""Small real Hugging Face Inference Providers smoke test for GitHub Actions."""
import os
import sys
import httpx

ENDPOINT = "https://router.huggingface.co/v1/chat/completions"


def main() -> int:
    token = os.getenv("HF_TOKEN", "").strip()
    if not token:
        print("SKIP: HF_TOKEN is not configured.")
        return 0
    model = os.getenv("HF_SMOKE_MODEL", "Qwen/Qwen4-35B-A3B:featherless-ai").strip()
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "Reply with the exact text UNFOLD_HF_OK."}],
        "temperature": 0,
        "max_tokens": 24,
    }
    try:
        response = httpx.post(
            ENDPOINT,
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
            json=payload,
            timeout=httpx.Timeout(90.0, connect=10.0),
        )
    except httpx.RequestError as exc:
        print("FAIL: Hugging Face request failed (" + exc.__class__.__name__ + ").")
        return 1
    if response.status_code >= 400:
        print("FAIL: Hugging Face returned HTTP " + str(response.status_code)
              + ". Check token permission, provider availability, and account billing.")
        return 1
    try:
        choices = response.json().get("choices", [])
        message = choices[0].get("message", {}) if choices else {}
        content = message.get("content") or message.get("reasoning_content")
    except (ValueError, TypeError, KeyError, IndexError):
        content = None
    if not isinstance(content, str) or not content.strip():
        print("FAIL: Provider returned no usable assistant completion.")
        return 1
    print("PASS: Real Hugging Face inference completed for " + model + ".")
    return 0


if __name__ == "__main__":
    sys.exit(main())
