#!/usr/bin/env python3
"""Redis Cache-Aside service for the REES46 pre-aggregated Q1/Q2 queries."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Literal

import redis
import yaml

import queries


QueryType = Literal["q1", "q2"]


@dataclass(frozen=True)
class CacheExecution:
    response_bytes: bytes
    cache_key: str
    query_type: QueryType
    cache_hit: bool
    backend_queries: int
    sql_execution_ms: float
    end_to_end_ms: float
    parameters: dict[str, Any]

    @property
    def cache_miss(self) -> bool:
        return not self.cache_hit

    def log_record(self) -> dict[str, Any]:
        record = asdict(self)
        record["response"] = json.loads(self.response_bytes)
        del record["response_bytes"]
        record["cache_miss"] = self.cache_miss
        return record


def create_redis_client(host: str = "127.0.0.1", port: int = 6379,
                        db: int = 0) -> redis.Redis:
    pool = redis.ConnectionPool(host=host, port=port, db=db, decode_responses=False)
    return redis.Redis(connection_pool=pool)


def normalize_request(query_type: str, brand: str, start_date: str,
                      end_date: str, k: int = 20) -> dict[str, Any]:
    if query_type not in {"q1", "q2"}:
        raise ValueError("query_type must be 'q1' or 'q2'")
    normalized_brand = queries.normalize_brand(brand)
    normalized_start, normalized_end = queries.validate_window(start_date, end_date)
    normalized_k: int | None = None
    if query_type == "q2":
        if isinstance(k, bool) or not isinstance(k, int) or k <= 0:
            raise ValueError("k must be a positive integer")
        normalized_k = k
    return {
        "query_type": query_type,
        "brand": normalized_brand,
        "start_date": normalized_start,
        "end_date": normalized_end,
        "k": normalized_k,
    }


def build_cache_key(namespace: str, scale: str, query_version: str,
                    request: dict[str, Any]) -> str:
    if not namespace or not namespace.strip():
        raise ValueError("namespace must not be empty")
    if not scale or not scale.strip():
        raise ValueError("scale must not be empty")
    if not query_version or not query_version.strip():
        raise ValueError("query_version must not be empty")
    identity = {
        "namespace": namespace,
        "scale": scale,
        "query_version": query_version,
        **request,
    }
    canonical = json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return f"rees46:{namespace}:{scale}:{request['query_type']}:{digest}"


class CacheAsideService:
    def __init__(self, database_path: Path, redis_client: redis.Redis, scale: str,
                 namespace: str, ttl_seconds: int = 300, query_version: str = "v1",
                 *, connect: Callable[[Path], sqlite3.Connection] = sqlite3.connect):
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int) or ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be a positive integer")
        self.database_path = Path(database_path)
        self.redis = redis_client
        self.scale = scale
        self.namespace = namespace
        self.ttl_seconds = ttl_seconds
        self.query_version = query_version
        self._conn = connect(self.database_path)
        self._conn.execute("PRAGMA query_only=ON")
        self.cache_hits = 0
        self.cache_misses = 0
        self.backend_queries = 0
        self._closed = False

    def close(self) -> None:
        if not self._closed:
            self._conn.close()
            self._closed = True

    def __enter__(self) -> "CacheAsideService":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()

    def execute(self, query_type: QueryType, brand: str, start_date: str,
                end_date: str, k: int = 20) -> CacheExecution:
        if self._closed:
            raise RuntimeError("CacheAsideService is closed")
        request_start = time.perf_counter_ns()
        request = normalize_request(query_type, brand, start_date, end_date, k)
        cache_key = build_cache_key(self.namespace, self.scale, self.query_version, request)
        logged_parameters = {
            "query_type": query_type,
            "brand_input": brand,
            "brand_normalized": request["brand"],
            "start_date_input": start_date,
            "end_date_input": end_date,
            "start_date": request["start_date"],
            "end_date": request["end_date"],
            "k_input": k,
            "k": request["k"],
        }
        cached = self.redis.get(cache_key)
        if cached is not None:
            response_bytes = cached if isinstance(cached, bytes) else str(cached).encode("utf-8")
            self.cache_hits += 1
            end_to_end_ms = (time.perf_counter_ns() - request_start) / 1_000_000
            return CacheExecution(
                response_bytes=response_bytes,
                cache_key=cache_key,
                query_type=query_type,
                cache_hit=True,
                backend_queries=0,
                sql_execution_ms=0.0,
                end_to_end_ms=end_to_end_ms,
                parameters=logged_parameters,
            )

        sql_start = time.perf_counter_ns()
        if query_type == "q1":
            response = queries.brand_summary(
                self._conn, "preagg", request["brand"], request["start_date"], request["end_date"]
            )
        else:
            response = queries.top_products(
                self._conn, "preagg", request["brand"], request["start_date"],
                request["end_date"], request["k"],
            )
        sql_execution_ms = (time.perf_counter_ns() - sql_start) / 1_000_000
        response_bytes = queries.serialize_response(response)
        self.redis.setex(cache_key, self.ttl_seconds, response_bytes)
        self.cache_misses += 1
        self.backend_queries += 1
        end_to_end_ms = (time.perf_counter_ns() - request_start) / 1_000_000
        return CacheExecution(
            response_bytes=response_bytes,
            cache_key=cache_key,
            query_type=query_type,
            cache_hit=False,
            backend_queries=1,
            sql_execution_ms=sql_execution_ms,
            end_to_end_ms=end_to_end_ms,
            parameters=logged_parameters,
        )


def load_redis_ttl(config_path: Path, key: str) -> int:
    with config_path.open(encoding="utf-8") as stream:
        config = yaml.safe_load(stream)
    return int(config["redis"][key])


def main() -> int:
    project = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=project / "data" / "rees46_S.db")
    parser.add_argument("--config", type=Path, default=project / "configs" / "experiment.yaml")
    parser.add_argument("--scale", default="S")
    parser.add_argument("--namespace")
    parser.add_argument("--query-version", default="v1")
    parser.add_argument("--brand", default="runail")
    parser.add_argument("--start-date", default="2019-12-01")
    parser.add_argument("--end-date", default="2020-01-01")
    parser.add_argument("--k", type=int, default=20)
    parser.add_argument("--redis-host", default="127.0.0.1")
    parser.add_argument("--redis-port", type=int, default=6379)
    parser.add_argument("--redis-db", type=int, default=0)
    parser.add_argument("--output", type=Path, default=project / "results" / "cache_smoke_S.json")
    args = parser.parse_args()

    namespace = args.namespace or f"b4-smoke-{uuid.uuid4().hex}"
    ttl = load_redis_ttl(args.config, "performance_ttl_seconds")
    client = create_redis_client(args.redis_host, args.redis_port, args.redis_db)
    client.ping()
    service = CacheAsideService(
        args.database, client, args.scale, namespace, ttl, args.query_version
    )
    executions: list[CacheExecution] = []
    keys: set[str] = set()
    try:
        for query_type in ("q1", "q2"):
            first = service.execute(query_type, args.brand, args.start_date, args.end_date, args.k)
            second = service.execute(query_type, args.brand, args.start_date, args.end_date, args.k)
            executions.extend([first, second])
            keys.add(first.cache_key)
        result = {
            "namespace": namespace,
            "ttl_seconds": ttl,
            "connection_pool_class": type(client.connection_pool).__name__,
            "service_totals": {
                "requests": len(executions),
                "cache_hits": service.cache_hits,
                "cache_misses": service.cache_misses,
                "backend_queries": service.backend_queries,
            },
            "executions": [item.log_record() for item in executions],
            "checks": {
                "first_requests_miss": not executions[0].cache_hit and not executions[2].cache_hit,
                "second_requests_hit": executions[1].cache_hit and executions[3].cache_hit,
                "hits_avoid_sql": executions[1].backend_queries == 0 and executions[3].backend_queries == 0,
                "q1_bytes_equal": executions[0].response_bytes == executions[1].response_bytes,
                "q2_bytes_equal": executions[2].response_bytes == executions[3].response_bytes,
            },
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if all(result["checks"].values()) else 1
    finally:
        service.close()
        if keys:
            client.delete(*keys)
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
