"""编号生成：按“前缀-日期”独立序号，行锁防并发重号。"""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from flow_agent.domain.common.enums import DocType
from flow_agent.persistence.models import NumberSeq, utcnow


class NumberingService:
    def __init__(self, prefix: str = "LV") -> None:
        self.prefix = prefix

    def _next_seq(self, session: Session, seq_key: str) -> int:
        row = session.execute(
            select(NumberSeq).where(NumberSeq.seq_key == seq_key).with_for_update()
        ).scalar_one_or_none()
        if row is None:
            row = NumberSeq(seq_key=seq_key, next_seq=1)
            session.add(row)
            session.flush()
        seq = row.next_seq
        row.next_seq = seq + 1
        return seq

    def next_request_no(
        self, session: Session, day: date | None = None, prefix: str | None = None
    ) -> str:
        day = day or utcnow().date()
        seq_key = f"{prefix or self.prefix}-{day:%Y%m%d}"
        seq = self._next_seq(session, seq_key)
        return f"{seq_key}-{seq:04d}"

    def next_doc_number(
        self, session: Session, doc_type: DocType, dept_code: str, year: int
    ) -> str:
        seq_key = f"DOC-{dept_code}-{doc_type.value}-{year}"
        seq = self._next_seq(session, seq_key)
        return f"{dept_code}〔{year}〕{seq:04d}号"

    @staticmethod
    def doc_number_pattern(dept_code: str, year: int) -> str:
        return f"{dept_code}〔{year}〕{{seq}}号"
