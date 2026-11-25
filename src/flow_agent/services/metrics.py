"""轻量 Prometheus 文本指标，不引入额外依赖。"""

from __future__ import annotations

import threading
import time
from collections import Counter


class Metrics:
    def __init__(self) -> None:
        self.started = time.monotonic()
        self._counters: Counter[str] = Counter()
        self._lock = threading.Lock()

    def inc(self, name: str, value: int = 1) -> None:
        with self._lock:
            self._counters[name] += value

    def render(self) -> str:
        with self._lock:
            counters = dict(self._counters)
        lines = [
            "# HELP flow_agent_up 服务是否存活",
            "# TYPE flow_agent_up gauge",
            "flow_agent_up 1",
            "# HELP flow_agent_uptime_seconds 运行时长",
            "# TYPE flow_agent_uptime_seconds gauge",
            f"flow_agent_uptime_seconds {time.monotonic() - self.started:.3f}",
        ]
        for name in sorted(counters):
            lines.append(f"flow_agent_{name} {counters[name]}")
        return "\n".join(lines) + "\n"


metrics = Metrics()
