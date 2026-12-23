"""The shapes of the mail module: what goes in and what comes out."""

from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from page.core.ports import RemoteMail


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


type _Line = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=200, pattern=r"^[^\r\n]*$")
]


class NoInput(_Request):
    pass


class ListMails(_Request):
    words: _Line = Field(default="", description="Only mails with these words, such as a name.")
    unread: bool = Field(default=True, description="Only unread mails.")


class ReadMail(_Request):
    number: int = Field(ge=1, description="From mail_list.")
    page: int = Field(default=1, ge=1, description="Long mails have several pages.")


class DraftMail(_Request):
    text: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20_000)
    ] = Field(description="Complete. No placeholders such as [Your Name].")
    answers: int | None = Field(
        default=None, ge=1, description="Number of the mail that this answers."
    )
    to: _Line = Field(default="", description="Address, only for a new mail.")
    subject: _Line = Field(default="", description="Only for a new mail.")

    @model_validator(mode="after")
    def _one_kind(self) -> Self:
        if self.answers is None and not (self.to and self.subject):
            raise ValueError("give `answers`, or `to` and `subject`")
        if self.answers is not None and self.to:
            raise ValueError("an answer goes to the sender, so leave out `to`")
        return self


class WatchMail(_Request):
    words: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=2, max_length=60, pattern=r"^[^\r\n]*$"
        ),
    ] = Field(description="A name, an address or a word of the subject.")
    on: bool = Field(default=True, description="false ends it.")


@dataclass(frozen=True)
class StoredMail:
    number: int
    mail: RemoteMail
    unread: bool


class SyncStatus(BaseModel):
    synced_at: datetime | None = None
    tried_at: datetime | None = None
    problem_code: str = ""
    problem: str = ""


class MailView(BaseModel):
    number: int
    sender: str
    subject: str
    when: str
    begins: str


class MailList(BaseModel):
    note: str
    mails: list[MailView]
    not_shown: int
    newsletters: int
    """How many of those that fit are newsletters. They come last."""


class MailText(BaseModel):
    number: int
    sender: str
    address: str
    subject: str
    when: str
    text: str
    page: int
    pages: int


class DraftSaved(BaseModel):
    to: str
    subject: str
    where: str = "in the drafts of the mailbox, not sent"


class Watching(BaseModel):
    words: list[str]


class SyncResult(BaseModel):
    unread: int
