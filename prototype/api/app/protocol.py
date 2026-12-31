import os
from typing import Literal
from pydantic import BaseModel, Field

MAX_SUBJECT_IDS = max(1, int(os.getenv("MAX_SUBJECT_IDS", "50")))


class Question(BaseModel):
    message: str = Field(max_length=8000, pattern=r"\S")
    response_mode: Literal["normal", "stream"]
    expected_revision: int = Field(ge=1)
    subject_ids: list[str] = Field(default_factory=list, max_length=MAX_SUBJECT_IDS)


class TeacherReply(BaseModel):
    content: str = Field(max_length=8000, pattern=r"\S")
    expected_revision: int = Field(ge=1)
