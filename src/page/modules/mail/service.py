"""The logic of the mail module.

Every few minutes a sync copies who wrote what into P.A.G.E's own table, with only the beginning of
each text. Lists come from that copy. The whole text of a mail is fetched when it is read, and not
kept. An answer becomes a draft in the owner's mailbox. Only the owner can send it, from a mail app.
"""

import re
from collections.abc import Sequence
from datetime import datetime, timedelta
from threading import Lock
from typing import Protocol
from zoneinfo import ZoneInfo

from page.core.clock import to_local
from page.core.errors import PageError
from page.core.ports import Clock, MailDraft, MailInBox, MailProvider, Notifier
from page.core.registry import Place, Row, Signal, Tile
from page.modules.mail.models import (
    DraftMail,
    DraftSaved,
    ListMails,
    MailList,
    MailText,
    MailView,
    NoInput,
    ReadMail,
    StoredMail,
    SyncResult,
    SyncStatus,
    Watching,
    WatchMail,
)

SYNC_EVERY = timedelta(minutes=5)
KEPT_FOR = timedelta(days=14)
NEWS_FOR = timedelta(days=1)
"""A mail is worth a message only this long after it arrived."""
MOST_MAILS = 8
"""How many mails one answer lists. A model sees only the first part of a longer answer."""
MOST_WATCHES = 30
PAGE_LENGTH = 1400
REFUSED = "mail_login_refused"
RETRY_REFUSED = timedelta(hours=6)
"""How long the regular sync waits after the login was refused, to not look like an attack."""
_SHORT = 110
_SHOWN_ROWS = 5
_ADDRESS = re.compile(r"[^\s@<>\",;:]+@[^\s@<>\",;:]+\.[^\s@<>\",;:]+")


class Mails(Protocol):
    """Where the copy of the inbox is kept."""

    def replace_all(self, inbox: Sequence[MailInBox], status: SyncStatus) -> None:
        """Make the copy the same as the inbox, in one step."""
        ...

    def save_status(self, status: SyncStatus) -> None: ...

    def clear(self) -> None: ...

    def status(self) -> SyncStatus: ...

    def all(self) -> list[StoredMail]:
        """The newest first."""
        ...

    def get(self, number: int) -> StoredMail | None: ...

    def watches(self) -> list[str]: ...

    def watch(self, words: str) -> None: ...

    def unwatch(self, words: str) -> None: ...


class MailService:
    def __init__(
        self,
        provider: MailProvider,
        mails: Mails,
        clock: Clock,
        zone: ZoneInfo,
        notifier: Notifier,
    ) -> None:
        self._provider = provider
        self._mails = mails
        self._clock = clock
        self._zone = zone
        self._notifier = notifier
        self._syncing = Lock()

    def connect(self, address: str, password: str, server: str) -> SyncResult:
        with self._syncing:
            self._provider.connect(address, password, server)
            self._mails.clear()  # It may be another mailbox than before.
        return self.sync(NoInput())

    def disconnect(self) -> None:
        """Forget the login and the copy. The mailbox itself stays as it is."""
        with self._syncing:
            self._provider.disconnect()
            self._mails.clear()

    def sync(self, request: NoInput) -> SyncResult:
        """Look into the inbox now. If that fails, the old copy stays and the reason is kept."""
        del request
        with self._syncing:
            now = self._clock.now()
            known = {item.mail.id for item in self._mails.all()}
            try:
                inbox = self._provider.recent(now - KEPT_FOR, known)
            except PageError as error:
                changes = {"tried_at": now, "problem_code": error.code, "problem": error.message}
                self._mails.save_status(self._mails.status().model_copy(update=changes))
                raise
            self._mails.replace_all(inbox, SyncStatus(synced_at=now, tried_at=now))
        return SyncResult(unread=sum(item.unread for item in inbox))

    def sync_regularly(self) -> None:
        """The job. Does nothing until the owner has connected a mailbox."""
        if not self._provider.connected:
            return
        status = self._mails.status()
        if (
            status.problem_code == REFUSED
            and status.tried_at is not None
            and self._clock.now() - status.tried_at < RETRY_REFUSED
        ):
            return
        try:
            self.sync(NoInput())
        except PageError as error:
            if error.code == REFUSED:
                # The key changes only after a sync that worked, so this is said once.
                since = status.synced_at.isoformat() if status.synced_at else "never"
                self._notifier.send(error.message, f"refused-{since}")
            raise

    def overview(self, request: ListMails) -> MailList:
        """The mails that fit, those from people first."""
        note = self._note(self._require_copy())
        words = request.words.casefold().split()
        found = [
            item
            for item in self._mails.all()
            if (item.unread or not request.unread) and all(word in _text(item) for word in words)
        ]
        found.sort(key=lambda item: item.mail.newsletter)
        return MailList(
            note=note,
            mails=[
                MailView(
                    number=item.number,
                    sender=item.mail.sender,
                    subject=item.mail.subject,
                    when=self._when(item),
                    begins=item.mail.beginning[:_SHORT],
                )
                for item in found[:MOST_MAILS]
            ],
            not_shown=max(0, len(found) - MOST_MAILS),
            newsletters=sum(item.mail.newsletter for item in found),
        )

    def read(self, request: ReadMail) -> MailText:
        """Fetch the whole text. The mail stays unread in the mailbox."""
        item = self._get(request.number)
        text = self._provider.read(item.mail.id) or "(This mail has no text.)"
        pages = [text[start : start + PAGE_LENGTH] for start in range(0, len(text), PAGE_LENGTH)]
        if request.page > len(pages):
            raise PageError("mail_page_unknown", f"This mail has only {len(pages)} pages.")
        return MailText(
            number=item.number,
            sender=item.mail.sender,
            address=item.mail.address,
            subject=item.mail.subject,
            when=self._when(item),
            text=pages[request.page - 1],
            page=request.page,
            pages=len(pages),
        )

    def draft(self, request: DraftMail) -> DraftSaved:
        """Put an answer or a new mail into the drafts of the mailbox. Doing it again is fine."""
        if request.answers is not None:
            mail = self._get(request.answers).mail
            subject = request.subject or mail.subject
            if not request.subject and not subject.casefold().startswith("re:"):
                subject = f"Re: {subject}"
            draft = MailDraft(mail.answer_to, subject, request.text, mail.message_id)
        else:
            draft = MailDraft(request.to, request.subject, request.text)
        if not _ADDRESS.fullmatch(draft.to):
            raise PageError("mail_address_invalid", f"“{draft.to}” is not an email address.")
        self._provider.save_draft(draft)
        return DraftSaved(to=draft.to, subject=draft.subject)

    def watch(self, request: WatchMail) -> Watching:
        """Tell the owner when a mail with these words arrives, or stop that."""
        if not request.on:
            self._mails.unwatch(request.words)
        elif len(self._mails.watches()) >= MOST_WATCHES:
            raise PageError("mail_watches_full", f"I am waiting for {MOST_WATCHES} things already.")
        else:
            self._mails.watch(request.words)
        return Watching(words=self._mails.watches())

    def signals(self) -> list[Signal]:
        """Each new mail for schedules, and those that the owner waits for also for the owner."""
        oldest = self._clock.now() - NEWS_FOR
        watches = [words.casefold() for words in self._mails.watches()]
        return [
            Signal(
                item.mail.id,
                f"Mail from {item.mail.sender}: {item.mail.subject}",
                event="new",
                silent=not any(words in _head(item) for words in watches),
            )
            for item in self._mails.all()
            if item.unread and item.mail.received_at >= oldest
        ]

    def briefing(self) -> list[str]:
        """Unread mails from people. Empty until a mailbox is connected."""
        status = self._mails.status()
        if status.synced_at is None:
            return [status.problem] if status.problem else []
        waiting = self._from_people()
        lines = [f"{item.mail.sender}: {item.mail.subject}" for item in waiting[:_SHOWN_ROWS]]
        if len(waiting) > _SHOWN_ROWS:
            lines.append(f"And {len(waiting) - _SHOWN_ROWS} more.")
        if status.problem:
            lines.append(self._note(status))
        return lines

    def tile(self) -> Tile:
        if self._mails.status().synced_at is None:
            return Tile("Mail", [], Place.YOU)
        rows = [
            Row(item.mail.sender, item.mail.subject, self._when(item))
            for item in self._from_people()[:_SHOWN_ROWS]
        ]
        return Tile("Mail", rows or [Row("Nothing unread")], Place.YOU)

    def _from_people(self) -> list[StoredMail]:
        return [item for item in self._mails.all() if item.unread and not item.mail.newsletter]

    def _get(self, number: int) -> StoredMail:
        found = self._mails.get(number)
        if found is None:
            raise PageError("mail_unknown", f"There is no mail {number}. List the mails again.")
        return found

    def _require_copy(self) -> SyncStatus:
        status = self._mails.status()
        if status.synced_at is None:
            if status.problem:
                raise PageError(status.problem_code, status.problem)
            raise PageError(
                "mail_not_connected", "Your mail is not connected. Run `page mail connect`."
            )
        return status

    def _note(self, status: SyncStatus) -> str:
        if status.synced_at is None:
            return ""
        note = f"As of {self._moment(status.synced_at)}."
        return f"{note} The last update failed: {status.problem}" if status.problem else note

    def _when(self, item: StoredMail) -> str:
        return self._moment(item.mail.received_at)

    def _moment(self, moment: datetime) -> str:
        local = to_local(moment, self._zone)
        if local.date() == to_local(self._clock.now(), self._zone).date():
            return f"{local:%H:%M}"
        return f"{local:%a} {local.day} {local:%b} {local:%H:%M}"


def _head(item: StoredMail) -> str:
    return f"{item.mail.sender} {item.mail.address} {item.mail.subject}".casefold()


def _text(item: StoredMail) -> str:
    return f"{_head(item)} {item.mail.beginning}".casefold()
