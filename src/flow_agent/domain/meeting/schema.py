"""会议室预约模型。"""

from __future__ import annotations

from datetime import date, datetime, time

from pydantic import BaseModel, Field

from flow_agent.domain.leave.schema import EmployeeBinding


class MeetingRoom(BaseModel):
    name: str
    capacity: int
    equipment: list[str] = Field(default_factory=list)
    project_id: str | None = None


class MeetingBooking(BaseModel):
    room_name: str
    meeting_date: date
    start_time: time
    end_time: time
    status: str = "APPROVED"


class MeetingContext(BaseModel):
    now: datetime
    timezone: str = "Asia/Shanghai"
    binding: EmployeeBinding
    rooms: list[MeetingRoom] = Field(default_factory=list)
    bookings: list[MeetingBooking] = Field(default_factory=list)
    source_text: str | None = None


class MeetingDraft(BaseModel):
    room_name: str | None = None
    meeting_date: date | None = None
    start_time: time | None = None
    end_time: time | None = None
    attendees: int | None = None
    equipment: list[str] = Field(default_factory=list)
    project_id: str | None = None
    purpose: str | None = None
