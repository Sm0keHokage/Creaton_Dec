import argparse
import sys

import httpx


def main() -> int:
    parser = argparse.ArgumentParser(description="Check observability stack health.")
    parser.add_argument("--prometheus-url", default="http://localhost:9090")
    parser.add_argument("--grafana-url", default="http://localhost:3000")
    parser.add_argument("--timeout", type=float, default=10.0)
    args = parser.parse_args()

    with httpx.Client(timeout=args.timeout) as client:
        prometheus_targets = client.get(
            f"{args.prometheus_url.rstrip('/')}/api/v1/targets"
        )
        if prometheus_targets.status_code != 200:
            print(f"FAIL prometheus targets: {prometheus_targets.status_code}")
            return 1

        active_targets = prometheus_targets.json().get("data", {}).get("activeTargets", [])
        gateway_targets = [
            target for target in active_targets
            if target.get("labels", {}).get("job") == "ai-gateway"
        ]
        if not gateway_targets:
            print("FAIL prometheus: ai-gateway target not found")
            return 1
        if not all(target.get("health") == "up" for target in gateway_targets):
            print(f"FAIL prometheus: ai-gateway target unhealthy: {gateway_targets}")
            return 1
        print("OK prometheus ai-gateway target is up")

        grafana_health = client.get(f"{args.grafana_url.rstrip('/')}/api/health")
        if grafana_health.status_code != 200:
            print(f"FAIL grafana health: {grafana_health.status_code}")
            return 1
        print("OK grafana health")

    return 0


if __name__ == "__main__":
    sys.exit(main())
