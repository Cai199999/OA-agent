"""限流与指标基础行为。"""

from flow_agent.services.metrics import Metrics
from flow_agent.services.ratelimit import SlidingWindowLimiter


def test_sliding_window_blocks_after_limit() -> None:
    limiter = SlidingWindowLimiter(limit=2, window_seconds=60)
    assert limiter.allow("actor-1") is True
    assert limiter.allow("actor-1") is True
    assert limiter.allow("actor-1") is False
    assert limiter.allow("actor-2") is True
    limiter.reset()
    assert limiter.allow("actor-1") is True


def test_metrics_render_prometheus_text() -> None:
    metrics = Metrics()
    metrics.inc("requests_total")
    metrics.inc("requests_total")
    text = metrics.render()
    assert "flow_agent_up 1" in text
    assert "flow_agent_requests_total 2" in text
    assert "flow_agent_uptime_seconds" in text
