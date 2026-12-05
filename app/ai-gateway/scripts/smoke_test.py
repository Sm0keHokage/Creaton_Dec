import argparse
import sys

import httpx


def main() -> int:
    parser = argparse.ArgumentParser(description="Run ai-gateway smoke checks.")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--api-key", required=True)
    parser.add_argument("--timeout", type=float, default=10.0)
    args = parser.parse_args()

    base_url = args.base_url.rstrip("/")
    headers = {"X-API-Key": args.api_key}

    checks = [
        ("GET", "/api/health", None),
        ("GET", "/metrics", None),
        ("POST", "/api/complete", {
            "messages": [{"role": "user", "content": "Return only: ok"}],
            "provider": "auto",
            "max_tokens": 5,
            "source": "smoke_test",
        }),
    ]

    with httpx.Client(timeout=args.timeout, verify=True) as client:
        for method, path, payload in checks:
            response = client.request(
                method,
                f"{base_url}{path}",
                headers=headers if path.startswith("/api/") else None,
                json=payload,
            )
            if response.status_code >= 400:
                print(f"FAIL {method} {path}: {response.status_code} {response.text[:300]}")
                return 1
            if path == "/metrics" and "ai_gateway_requests_total" not in response.text:
                print("FAIL GET /metrics: expected ai_gateway_requests_total")
                return 1
            print(f"OK {method} {path}: {response.status_code}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
