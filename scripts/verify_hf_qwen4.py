"""Small live inference check for the GitHub Actions HF_TOKEN secret."""
import json
import os
import sys
import urllib.error
import urllib.request

MODEL = os.getenv("HF_QWEN4_MODEL", "Qwen/Qwen4-35B-A3B:featherless-ai")
TOKEN = os.getenv("HF_TOKEN", "").strip()
ENDPOINT = "https://router.huggingface.co/v1/chat/completions"


def main() -> int:
    if not TOKEN:
        print("HF Qwen4 smoke test skipped: HF_TOKEN secret is not configured.")
        return 0
    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": "Return exactly UNFOLD_READY and nothing else."},
            {"role": "user", "content": "Confirm that this model endpoint is responding."},
        ],
        "temperature": 0,
        "max_tokens": 64,
    }
    request = urllib.request.Request(
        ENDPOINT,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            error_body = json.loads(exc.read(4096).decode("utf-8", errors="replace"))
            error_value = error_body.get("error") if isinstance(error_body, dict) else None
            if isinstance(error_value, dict):
                error_value = error_value.get("message")
            if isinstance(error_value, str):
                detail = " " + error_value[:240]
        except (ValueError, OSError):
            pass
        if exc.code == 402:
            print("HF Qwen4 inference smoke test is blocked by provider billing/credits (HTTP 402)." + detail)
        else:
            print(f"HF Qwen4 inference smoke test failed: HTTP {exc.code}." + detail)
        return 1
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        print(f"HF Qwen4 smoke test failed: {type(exc).__name__}.")
        return 1
    try:
        answer = body["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        print("HF Qwen4 smoke test failed: no assistant message in response.")
        return 1
    if not isinstance(answer, str) or "UNFOLD_READY" not in answer:
        print("HF Qwen4 smoke test failed: expected response marker was not returned.")
        return 1
    print("HF Qwen4 inference smoke test passed.")
    print("Model:", MODEL)
    print("Provider:", MODEL.rsplit(":", 1)[-1] if ":" in MODEL else "auto")
    return 0


if __name__ == "__main__":
    sys.exit(main())
