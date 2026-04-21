from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, List


@dataclass
class Task:
    user_id: int
    title: str
    start_time: datetime
    id: Optional[int] = None
    description: str = ""
    end_time: Optional[datetime] = None
    google_event_id: Optional[str] = None
    reminders: List[int] = field(default_factory=lambda: [60, 15])
    status: str = "pending"
    created_at: datetime = field(default_factory=datetime.now)


@dataclass
class ParsedTask:
    title: str
    start_time: datetime
    description: str = ""
    end_time: Optional[datetime] = None
    reminders: List[int] = field(default_factory=lambda: [60, 15])
    conflicts: List[str] = field(default_factory=list)
    suggestion: Optional[str] = None
