"""编号生成：按“前缀-日期”独立序号，行锁防并发重号。"""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from flow_agent.persistence.models import NumberSeq, utcnow


class NumberingService:
    def __init__(self, prefix: str = "LV") -> None:
        self.prefix = prefix

    def next_request_no(self, session: Session, day: date | None = None) -> str:
        day = day or utcnow().date()
        seq_key = f"{self.prefix}-{day:%Y%m%d}"
        row = session.execute(
            select(NumberSeq).where(NumberSeq.seq_key == seq_key).with_for_update()
        ).scalar_one_or_none()
        if row is None:
            row = NumberSeq(seq_key=seq_key, next_seq=1)
            session.add(row)
            session.flush()
        seq = row.next_seq
        row.next_seq = seq + 1
        return f"{seq_key}-{seq:04d}"
