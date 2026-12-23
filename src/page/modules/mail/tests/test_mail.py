"""The mail module with a pretended mailbox."""

from collections.abc import Collection
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fakes import FakeClock, source

from page.core.config import Settings
from page.core.errors import PageError
from page.core.instant import InstantRoute
from page.core.modules import Modules
from page.core.ports import MailDraft, MailInBox, RemoteMail
from page.core.registry import Registry
from page.core.runner import ToolRunner
from page.modules.mail import register
from page.modules.mail.service import PAGE_LENGTH, RETRY_REFUSED


class Mailbox:
    def __init__(self, clock: FakeClock) -> None:
        self.connected = True
        self.clock = clock
        self.mails: dict[str, tuple[RemoteMail, bool]] = {}
        self.texts: dict[str, str] = {}
        self.drafts: list[MailDraft] = []
        self.problem: PageError | None = None
        self.visits = 0

    def arrive(self, sender: str, subject: str, *, newsletter: bool = False) -> str:
        mail_id = f"1-{len(self.mails) + 1}"
        address = f"{sender.split()[0].casefold()}@mail.example"
        mail = RemoteMail(
            id=mail_id,
            sender=sender,
            address=address,
            answer_to=address,
            subject=subject,
            message_id=f"<{mail_id}@mail.example>",
            received_at=self.clock.now(),
            newsletter=newsletter,
            beginning=f"About {subject}",
        )
        self.mails[mail_id] = (mail, True)
        return mail_id

    def connect(self, address: str, password: str, server: str) -> None: ...

    def disconnect(self) -> None:
        self.connected = False

    def recent(self, since: datetime, known: Collection[str]) -> list[MailInBox]:
        del since
        self.visits += 1
        if self.problem is not None:
            raise self.problem
        return [
            MailInBox(key, unread, None if key in known else mail)
            for key, (mail, unread) in self.mails.items()
        ]

    def read(self, mail_id: str) -> str:
        return self.texts.get(mail_id, "Short.")

    def save_draft(self, draft: MailDraft) -> None:
        self.drafts.append(draft)


class Desk:
    def __init__(self, folder: Path, clock: FakeClock) -> None:
        self.clock = clock
        self.box = Mailbox(clock)

        def with_box(registry: Registry) -> None:
            register(registry, self.box)

        settings = Settings(data_dir=folder, timezone="America/New_York")
        self.modules = Modules(settings, clock, [source("mail", with_box)])
        self.modules.migrate()
        self.runner = ToolRunner(self.modules)
        self.instant = InstantRoute(self.modules, self.runner)

    def sync(self) -> None:
        self.runner.run("mail_sync", {})

    def notices(self) -> list[str]:
        return [notice.text for notice in self.modules.outbox.undelivered("test")]


@pytest.fixture
def desk(tmp_path: Path, clock: FakeClock) -> Desk:
    return Desk(tmp_path, clock)


def test_people_come_before_newsletters(desk: Desk) -> None:
    desk.box.arrive("Ada", "Lunch")
    desk.box.arrive("Shop", "Sale", newsletter=True)
    desk.sync()
    answer = desk.instant.answer("check my mail").text
    assert answer.splitlines()[:2] == ["1. Ada: Lunch (07:00)", "2. Shop: Sale (07:00)"]
    [section] = desk.modules.sections()
    assert section.lines == ["Ada: Lunch"]
    [tile] = desk.modules.tiles()
    assert [row.text for row in tile.rows] == ["Ada"]


def test_the_copy_follows_the_mailbox(desk: Desk) -> None:
    lunch, dinner = desk.box.arrive("Ada", "Lunch"), desk.box.arrive("Bo", "Dinner")
    desk.sync()
    desk.box.mails[lunch] = (desk.box.mails[lunch][0], False)
    del desk.box.mails[dinner]
    desk.sync()
    assert "No unread mail" in desk.instant.answer("any new mail").text
    found = desk.runner.run("mail_list", {"unread": False, "words": "ada lunch"})
    assert "Lunch" in found.model_dump_json()
    assert "Dinner" not in desk.runner.run("mail_list", {"unread": False}).model_dump_json()


def test_long_mails_have_pages(desk: Desk) -> None:
    desk.box.texts[desk.box.arrive("Ada", "Story")] = "x" * PAGE_LENGTH + "the end"
    desk.sync()
    assert "(Page 1 of 2)" in desk.instant.answer("read mail 1").text
    assert '"the end"' in desk.runner.run("mail_read", {"number": 1, "page": 2}).model_dump_json()
    with pytest.raises(PageError, match="only 2 pages"):
        desk.runner.run("mail_read", {"number": 1, "page": 3})
    with pytest.raises(PageError, match="no mail 9"):
        desk.runner.run("mail_read", {"number": 9})


def test_drafts(desk: Desk) -> None:
    desk.box.arrive("Ada", "Lunch")
    desk.sync()
    desk.runner.run("mail_draft", {"answers": 1, "text": "Yes."})
    desk.runner.run("mail_draft", {"to": "bo@mail.example", "subject": "Hi", "text": "Hello."})
    assert desk.box.drafts == [
        MailDraft("ada@mail.example", "Re: Lunch", "Yes.", "<1-1@mail.example>"),
        MailDraft("bo@mail.example", "Hi", "Hello."),
    ]
    for wrong in (
        {"text": "To nobody."},
        {"answers": 1, "to": "bo@mail.example", "text": "Elsewhere."},
        {"to": "Bo", "subject": "Hi", "text": "Hello."},
        {"to": "a@b.example, c@d.example", "subject": "Hi", "text": "Hello."},
        {"to": "bo@mail.example", "subject": "Hi\nBcc: c@d.example", "text": "Hello."},
    ):
        with pytest.raises(PageError):
            desk.runner.run("mail_draft", wrong)
    assert len(desk.box.drafts) == 2


def test_no_tool_sends_and_all_are_private(desk: Desk) -> None:
    [registry] = desk.modules.active
    assert set(registry.tools) == {
        "mail_list",
        "mail_read",
        "mail_draft",
        "mail_watch",
        "mail_sync",
    }
    assert all(tool.private for tool in registry.tools.values())


def test_waiting_for_a_mail(desk: Desk) -> None:
    assert "Ada" in desk.instant.answer("tell me when Ada writes").text
    desk.box.arrive("Ada Example", "Lunch")
    desk.box.arrive("Bo", "Dinner")
    desk.sync()
    signals = desk.modules.signals()
    assert [(signal.event, signal.silent) for signal in signals] == [
        ("mail.new", True),
        ("mail.new", False),
    ]
    assert signals[1].text == "Mail from Ada Example: Lunch"
    desk.runner.run("mail_watch", {"words": "ada", "on": False})
    assert all(signal.silent for signal in desk.modules.signals())
    desk.clock.advance(timedelta(days=2))
    assert desk.modules.signals() == []


def test_a_refused_login_is_told_once_and_left_alone(desk: Desk) -> None:
    job = desk.modules.active[0].jobs["mail_sync"]
    desk.box.problem = PageError("mail_login_refused", "The login was refused.")
    with pytest.raises(PageError):
        job.run()
    job.run()
    assert desk.box.visits == 1
    desk.clock.advance(RETRY_REFUSED)
    with pytest.raises(PageError):
        job.run()
    assert desk.notices() == ["The login was refused."]
    with pytest.raises(PageError, match="refused"):
        desk.runner.run("mail_list", {})
    desk.box.problem = None
    desk.sync()
    desk.box.problem = PageError("mail_unreachable", "It cannot be reached.")
    with pytest.raises(PageError):
        job.run()
    assert "The last update failed" in desk.instant.answer("any new mail").text


def test_without_a_mailbox(desk: Desk) -> None:
    desk.box.connected = False
    desk.modules.active[0].jobs["mail_sync"].run()
    assert desk.box.visits == 0
    assert desk.modules.sections() == []
    assert desk.modules.tiles() == []
    with pytest.raises(PageError, match="page mail connect"):
        desk.instant.answer("any new mail")
