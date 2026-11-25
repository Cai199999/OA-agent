"""事件总线端口。

S0 只冻结契约，不选实现。P2 默认：

  outbox（MySQL，本地事务） + Redis Stream（消费组/ack/pending） + 业务唯一键幂等

未来量级或多消费方上来时，只需新增 `KafkaEventBus` 适配器，
业务代码不感知。事件信封带 `version`，保证协议可演进。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class DomainEvent:
    """领域事件信封；字段变更必须升 version。"""

    event_id: str
    event_type: str
    version: int
    occurred_at: datetime
    aggregate_type: str
    aggregate_id: str
    payload: Mapping[str, Any]
    trace_id: str | None = None


EventHandler = Callable[[DomainEvent], None]


class EventBus(Protocol):
    """发布/订阅端口；实现可以是 outbox、Redis Stream 或 Kafka。"""

    def publish(self, event: DomainEvent) -> None:
        """发布事件；实现需保证至少一次投递或本地事务内落 outbox。"""
        ...

    def subscribe(self, event_type: str, handler: EventHandler) -> None:
        """订阅事件；实现需保证重复投递时消费者可幂等处理。"""
        ...


class NoopEventBus:
    """S0 占位实现：只丢弃事件，用于骨架和单测。"""

    def publish(self, event: DomainEvent) -> None:
        return None

    def subscribe(self, event_type: str, handler: EventHandler) -> None:
        return None
