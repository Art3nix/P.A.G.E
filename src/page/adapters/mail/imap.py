"""Reads a mailbox over IMAP, and adds drafts to it.

The inbox is opened for reading only, so nothing is marked as read, moved or deleted. There is no
code that sends a mail. The only thing it writes is a new draft, in the folder for drafts.
"""

import hashlib
import imaplib
import json
import os
import re
import ssl
from collections.abc import Callable, Collection, Generator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from email.message import EmailMessage
from pathlib import Path
from typing import cast

from pydantic import BaseModel, ValidationError

from page.adapters.keys import is_open_to_others
from page.adapters.mail.text import beginning, parse, quoted_parts_removed, readable
from page.core.errors import PageError
from page.core.ports import MailDraft, MailInBox, RemoteMail

LOGIN_NAME = "mail-login.json"
SERVERS = {
    "gmail.com": "imap.gmail.com",
    "googlemail.com": "imap.gmail.com",
    "icloud.com": "imap.mail.me.com",
    "me.com": "imap.mail.me.com",
    "mac.com": "imap.mail.me.com",
}
"""Where the mailbox is, by the end of the address. Others are asked for."""
WITHOUT_PASSWORDS = {"outlook.com", "hotmail.com", "live.com", "msn.com"}
"""Microsoft stopped accepting passwords from mail programs."""
MOST_MAILS = 100
"""How many mails a look into the inbox covers, the newest first."""
_SILENCE_SECONDS = 15
_BEGINNING_BYTES = 40_000
_LONGEST_MAIL = 2_000_000
_BATCH = 20

type Open = Callable[[str], imaplib.IMAP4]
"""Connects to a server by its name."""


def open_securely(server: str) -> imaplib.IMAP4:
    return imaplib.IMAP4_SSL(
        server, ssl_context=ssl.create_default_context(), timeout=_SILENCE_SECONDS
    )


class _Login(BaseModel):
    address: str
    user: str
    password: str
    server: str


class ImapMailbox:
    """A `MailProvider` for every service that still accepts a password for IMAP."""

    def __init__(self, data_dir: Path, open_server: Open = open_securely) -> None:
        self._path = data_dir / LOGIN_NAME
        self._open = open_server

    @property
    def connected(self) -> bool:
        return self._path.is_file()

    def connect(self, address: str, password: str, server: str) -> None:
        address, server = address.strip(), server.strip().lower()
        password = password.strip()
        name, _, domain = address.rpartition("@")
        domain = domain.lower()
        if not name or not domain or not password or not (address + password).isascii():
            raise PageError("mail_login_invalid", "Give your email address and an app password.")
        if domain in WITHOUT_PASSWORDS and not server:
            raise PageError(
                "mail_not_supported", "Microsoft lets no program read mail with a password."
            )
        server = server or SERVERS.get(domain, "")
        if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", server):
            raise PageError(
                "mail_server_unknown", "Give the IMAP server of your mail service with --server."
            )
        if server == "imap.gmail.com":
            password = password.replace(" ", "")  # Google shows it in four groups.
        # iCloud wants the name without the end of the address, but not always.
        logins = [_Login(address=address, user=address, password=password, server=server)]
        if server == "imap.mail.me.com":
            logins.append(logins[0].model_copy(update={"user": name}))
        for login in logins:
            try:
                with self._session(login):
                    pass
            except PageError as error:
                if error.code != "mail_login_refused" or login is logins[-1]:
                    raise
            else:
                self._save(login)
                return

    def disconnect(self) -> None:
        self._path.unlink(missing_ok=True)

    def recent(self, since: datetime, known: Collection[str]) -> list[MailInBox]:
        with self._session(self._load()) as server:
            box = _open_inbox(server)
            answer = _checked(server.uid("SEARCH", f"SINCE {since.astimezone(UTC):%d-%b-%Y}"))
            numbers = b" ".join(part for part in answer if isinstance(part, bytes)).split()
            wanted = sorted(map(int, numbers))[-MOST_MAILS:]
            unread = _unread(server, wanted)
            new = [number for number in wanted if f"{box}-{number}" not in known]
            mails: dict[int, RemoteMail] = {}
            for start in range(0, len(new), _BATCH):
                for number, received_at, raw in _fetch(
                    server, new[start : start + _BATCH], _BEGINNING_BYTES
                ):
                    mails[number] = _mail(f"{box}-{number}", received_at, raw)
            return [
                MailInBox(f"{box}-{number}", number in unread, mails.get(number))
                for number in wanted
                if number not in new or number in mails
            ]

    def read(self, mail_id: str) -> str:
        box, _, number = mail_id.partition("-")
        with self._session(self._load()) as server:
            if _open_inbox(server) != box:
                raise _gone()
            for _, _, raw in _fetch(server, [int(number)], _LONGEST_MAIL):
                return quoted_parts_removed(readable(parse(raw)))
        raise _gone()

    def save_draft(self, draft: MailDraft) -> None:
        login = self._load()
        message = _message(draft, login.address)
        with self._session(login) as server:
            folder = _drafts_folder(server)
            _checked(server.select(folder, readonly=True))
            same = _checked(server.uid("SEARCH", f'HEADER Message-ID "{message["Message-ID"]}"'))
            if any(isinstance(part, bytes) and part.strip() for part in same):
                return
            raw = message.as_bytes(policy=message.policy.clone(linesep="\r\n"))
            _checked(server.append(folder, r"(\Draft \Seen)", "", raw))

    @contextmanager
    def _session(self, login: _Login) -> Generator[imaplib.IMAP4]:
        """Sign in, and turn whatever goes wrong into a PageError."""
        try:
            server = self._open(login.server)
        except (OSError, imaplib.IMAP4.error):
            raise PageError("mail_unreachable", f"{login.server} cannot be reached.") from None
        try:
            try:
                server.login(login.user, login.password)
            except imaplib.IMAP4.abort:
                raise
            except imaplib.IMAP4.error:
                raise PageError(
                    "mail_login_refused",
                    f"{login.server} refused the login. Create a new app password and run"
                    " `page mail connect`.",
                ) from None
            yield server
        except (OSError, imaplib.IMAP4.error):
            raise PageError("mail_failed", f"{login.server} did not answer as expected.") from None
        finally:
            with suppress(OSError, imaplib.IMAP4.error):
                server.logout()

    def _load(self) -> _Login:
        try:
            if is_open_to_others(self._path):
                raise PageError(
                    "not_private",
                    f"Other users can read {self._path}. Run `chmod 600` on it, then retry.",
                )
            return _Login.model_validate_json(self._path.read_bytes())
        except FileNotFoundError:
            raise PageError(
                "mail_not_connected", "Your mail is not connected. Run `page mail connect`."
            ) from None
        except (OSError, ValidationError):
            raise PageError(
                "mail_login_damaged", "The saved login cannot be read. Run `page mail connect`."
            ) from None

    def _save(self, login: _Login) -> None:
        """Write a file that only this user can read, and put it in place in one step."""
        fresh = self._path.with_suffix(".new")
        try:
            self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            fresh.unlink(missing_ok=True)
            descriptor = os.open(fresh, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                json.dump(login.model_dump(), file)
            fresh.replace(self._path)
        except OSError:
            raise PageError(
                "mail_login_unsaved", f"Cannot save the login at {self._path}."
            ) from None


def _checked(answer: tuple[str, object]) -> list[object]:
    kind, data = answer
    if kind != "OK":
        raise imaplib.IMAP4.error
    return cast(list[object], data)


def _open_inbox(server: imaplib.IMAP4) -> str:
    """Open it for reading only. Returns a number that changes if the server numbers mails anew."""
    _checked(server.select("INBOX", readonly=True))
    _, [validity] = server.response("UIDVALIDITY")
    return validity.decode() if isinstance(validity, bytes) else "0"


def _set(numbers: Collection[int]) -> str:
    return ",".join(map(str, numbers))


def _unread(server: imaplib.IMAP4, numbers: Collection[int]) -> set[int]:
    if not numbers:
        return set()
    lines = _checked(server.uid("FETCH", _set(numbers), "(FLAGS)"))
    unread: set[int] = set()
    for line in lines:
        if isinstance(line, bytes) and rb"\Seen" not in line and (found := _UID.search(line)):
            unread.add(int(found[1]))
    return unread


_UID = re.compile(rb"\bUID (\d+)")
_RECEIVED = re.compile(rb'INTERNALDATE "([^"]+)"')


def _fetch(
    server: imaplib.IMAP4, numbers: Collection[int], size: int
) -> list[tuple[int, datetime, bytes]]:
    """The number, time and content of mails, up to `size` bytes each. PEEK leaves them unread."""
    parts = _checked(server.uid("FETCH", _set(numbers), f"(INTERNALDATE BODY.PEEK[]<0.{size}>)"))
    found: list[tuple[bytes, bytes]] = []
    for part in parts:
        if isinstance(part, tuple):
            described, raw = cast(tuple[bytes, bytes], part)
            found.append((described, raw))
        elif isinstance(part, bytes) and found:
            # What a server says after the content belongs to the same mail.
            described, raw = found[-1]
            found[-1] = (described + part, raw)
    mails: list[tuple[int, datetime, bytes]] = []
    for described, raw in found:
        number, received = _UID.search(described), _RECEIVED.search(described)
        if number and received:
            text = received[1].decode("ascii", errors="replace").strip()
            try:
                at = datetime.strptime(text, "%d-%b-%Y %H:%M:%S %z")
            except ValueError:
                raise imaplib.IMAP4.error from None
            mails.append((int(number[1]), at.astimezone(UTC), raw))
    return mails


def _mail(mail_id: str, received_at: datetime, raw: bytes) -> RemoteMail:
    parsed = parse(raw)
    return RemoteMail(
        id=mail_id,
        sender=parsed.sender,
        address=parsed.address,
        answer_to=parsed.answer_to,
        subject=parsed.subject,
        message_id=parsed.message_id,
        received_at=received_at,
        newsletter=parsed.newsletter,
        beginning=beginning(quoted_parts_removed(readable(parsed))),
    )


def _drafts_folder(server: imaplib.IMAP4) -> str:
    """The folder that the server marks for drafts, whatever its name is in this language."""
    for line in _checked(server.list()):
        if isinstance(line, bytes) and (found := _DRAFTS.fullmatch(line)):
            name = found[1].decode("ascii", errors="replace")
            return name if name.startswith('"') else f'"{name}"'
    return '"Drafts"'


_DRAFTS = re.compile(rb'\([^)]*\\Drafts\b[^)]*\) (?:"[^"]*"|NIL) (.+)', re.IGNORECASE)


def _message(draft: MailDraft, address: str) -> EmailMessage:
    message = EmailMessage()
    content = "\n".join((address, draft.to, draft.subject, draft.text, draft.answers))
    # Made from the content, so that a second try finds the first one.
    key = hashlib.sha256(content.encode()).hexdigest()[:32]
    try:
        message["Message-ID"] = f"<{key}@page.invalid>"
        message["From"] = address
        message["To"] = draft.to
        message["Subject"] = draft.subject
        message["Date"] = datetime.now(UTC)
        if draft.answers:
            message["In-Reply-To"] = message["References"] = draft.answers
    except ValueError:
        raise PageError("mail_draft_invalid", "This address or subject cannot be used.") from None
    message.set_content(draft.text)
    return message


def _gone() -> PageError:
    return PageError("mail_gone", "This mail is not in the inbox any more.")
