from datetime import datetime

from pydantic import BaseModel


class AddGreeting(BaseModel):
    name: str


class Greeting(BaseModel):
    text: str
    created_at: datetime
