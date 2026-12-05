import argparse
import asyncio
import statistics
import time

import httpx


async def send_request(client: httpx.AsyncClient, url: str, headers: dict, payload: dict) -> tuple[int, float]:
    start = time.perf_counter()
    try:
        response = await client.post(url, headers=headers, json=payload)
        return response.status_code, time.perf_counter() - start
    except Exception:
        return 0, time.perf_counter() - start


def percentile(values: list[float], percent: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(len(ordered) * percent / 100))
    return ordered[index]


async def main_async() -> int:
    parser = argparse.ArgumentParser(description="Load test ai-gateway complete endpoint.")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--api-key", required=True)
    parser.add_argument("--requests", type=int, default=50)
    parser.add_argument("--concurrency", type=int, default=5)
    parser.add_argument("--provider", default="auto")
    parser.add_argument("--model", default="")
    parser.add_argument("--source", default="load_test")
    args = parser.parse_args()

    url = f"{args.base_url.rstrip('/')}/api/complete"
    headers = {"X-API-Key": args.api_key, "X-Source": args.source}
    payload = {
        "messages": [{"role": "user", "content": "Return one short word."}],
        "provider": args.provider,
        "model": args.model or None,
        "max_tokens": 10,
        "source": args.source,
    }

    semaphore = asyncio.Semaphore(args.concurrency)
    latencies = []
    statuses = []

    async with httpx.AsyncClient(timeout=60.0) as client:
        async def bounded_request():
            async with semaphore:
                status, latency = await send_request(client, url, headers, payload)
                statuses.append(status)
                latencies.append(latency)

        await asyncio.gather(*(bounded_request() for _ in range(args.requests)))

    success = sum(1 for status in statuses if 200 <= status < 300)
    print(f"requests={args.requests} success={success} errors={args.requests - success}")
    print(f"statuses={dict(sorted((status, statuses.count(status)) for status in set(statuses)))}")
    print(f"p50={statistics.median(latencies):.3f}s p95={percentile(latencies, 95):.3f}s p99={percentile(latencies, 99):.3f}s")
    return 0 if success == args.requests else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main_async()))
