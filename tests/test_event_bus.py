from datetime import datetime, timezone

from flow_agent.ports.event_bus import DomainEvent, NoopEventBus


def test_noop_event_bus_accepts_event() -> None:
    bus = NoopEventBus()
    event = DomainEvent(
        event_id="evt_1",
        event_type="request.submitted",
        version=1,
        occurred_at=datetime.now(timezone.utc),
        aggregate_type="request",
        aggregate_id="req_1",
        payload={"form_type": "LEAVE"},
        trace_id="trc_1",
    )
    bus.publish(event)
    bus.subscribe("request.submitted", lambda _: None)
