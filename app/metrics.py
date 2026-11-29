import time
from flask import Flask, Response, g, request
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

HTTP_REQUESTS_TOTAL = Counter(
    "http_requests_total",
    "Total HTTP requests served by the Flask application",
    ["method", "endpoint", "status"],
)

HTTP_REQUEST_DURATION = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "endpoint"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
)

AI_REQUEST_DURATION = Histogram(
    "ai_request_duration_seconds",
    "End-to-end AI inference latency in seconds",
    ["model", "status"],
    buckets=(0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 40.0, 60.0),
)

AI_TTFT_SECONDS = Histogram(
    "ai_time_to_first_token_seconds",
    "Time to first token for AI responses in seconds",
    ["model"],
    buckets=(0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0),
)

AI_TOKENS_PER_SECOND = Histogram(
    "ai_tokens_per_second",
    "Generated tokens per second during AI inference",
    ["model"],
    buckets=(1, 2, 5, 10, 15, 20, 30, 50, 100),
)


def init_metrics(app: Flask) -> None:
    @app.before_request
    def _start_timer() -> None:
        g._req_start = time.perf_counter()

    @app.after_request
    def _record_request(response: Response) -> Response:
        if request.path != "/metrics":
            endpoint = request.endpoint or request.path
            elapsed = time.perf_counter() - getattr(g, "_req_start", time.perf_counter())
            HTTP_REQUESTS_TOTAL.labels(
                method=request.method,
                endpoint=endpoint,
                status=str(response.status_code),
            ).inc()
            HTTP_REQUEST_DURATION.labels(
                method=request.method,
                endpoint=endpoint,
            ).observe(elapsed)
        return response

    @app.route("/metrics")
    def metrics() -> Response:
        return Response(generate_latest(), mimetype=CONTENT_TYPE_LATEST)