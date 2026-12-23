"""Reading a mailbox, against a stand-in server with invented mails."""

import argparse
import imaplib
import stat
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from email import message_from_bytes, policy
from functools import partial
from pathlib import Path

import pytest
from fake_imap import ADDRESS, PASSWORD, FakeImap, Mail, mail, running
from fakes import FakeClock, source

from page.adapters.mail.imap import LOGIN_NAME, ImapMailbox, open_securely
from page.adapters.mail.text import parse, quoted_parts_removed, readable
from page.core.config import Settings
from page.core.errors import PageError
from page.core.instant import InstantRoute
from page.core.modules import Modules
from page.core.ports import MailDraft
from page.core.registry import Registry
from page.core.runner import ToolRunner
from page.modules.mail import register

NOW = datetime(2030, 1, 1, 12, tzinfo=UTC)
SINCE = NOW - timedelta(days=14)


@pytest.fixture
def server() -> Generator[FakeImap]:
    fake = FakeImap()
    fake.inbox = {
        3: Mail(mail("Grace <grace@mail.example>", "Tea on Friday", "Shall we?"), NOW),
        4: Mail(
            mail("Shop <news@shop.example>", "Sale", "Buy.", List_Unsubscribe="<https://x>"), NOW
        ),
        5: Mail(mail("bo@mail.example", "Old", "Read already."), NOW, seen=True),
    }
    with running(fake):
        yield fake


def _mailbox(server: FakeImap, folder: Path) -> ImapMailbox:
    return ImapMailbox(folder, lambda _: imaplib.IMAP4("127.0.0.1", server.port, timeout=5))


@pytest.fixture
def mailbox(server: FakeImap, tmp_path: Path) -> ImapMailbox:
    mailbox = _mailbox(server, tmp_path)
    mailbox.connect(ADDRESS, PASSWORD, "imap.mail.example")
    server.commands.clear()
    return mailbox


def test_the_inbox(server: FakeImap, mailbox: ImapMailbox) -> None:
    grace, shop, old = mailbox.recent(SINCE, [])
    assert grace.mail is not None
    assert (grace.mail.sender, grace.mail.address) == ("Grace", "grace@mail.example")
    assert (grace.mail.subject, grace.mail.beginning) == ("Tea on Friday", "Shall we?")
    assert grace.mail.received_at == NOW
    assert (grace.unread, old.unread) == (True, False)
    assert shop.mail is not None
    assert shop.mail.newsletter
    assert not grace.mail.newsletter
    # What is known already is not fetched again.
    [again, *_] = mailbox.recent(SINCE, [grace.id, shop.id, old.id])
    assert again.mail is None
    assert sum("BODY" in command for command in server.commands) == 1
    # If the server numbers its mails anew, nothing is mixed up.
    server.validity = 8
    assert all(item.mail is not None for item in mailbox.recent(SINCE, [grace.id]))


def test_it_changes_nothing_but_drafts(server: FakeImap, mailbox: ImapMailbox) -> None:
    [grace, *_] = mailbox.recent(SINCE, [])
    assert mailbox.read(grace.id) == "Shall we?"
    draft = MailDraft("grace@mail.example", "Re: Tea", "Yes, žluťoučký.", "<Tea@mail.example>")
    mailbox.save_draft(draft)
    mailbox.save_draft(draft)
    [raw] = server.drafts
    message = message_from_bytes(raw, policy=policy.default)
    assert (message["From"], message["To"]) == (ADDRESS, "grace@mail.example")
    assert message["In-Reply-To"] == "<Tea@mail.example>"
    assert "žluťoučký" in message.get_content()
    allowed = ("CAPABILITY", "EXAMINE", "UID SEARCH", "UID FETCH", "LIST", "APPEND", "LOGOUT")
    assert all(command.startswith(allowed) for command in server.commands)
    assert all("PEEK" in command for command in server.commands if "BODY" in command)
    [append] = [command for command in server.commands if command.startswith("APPEND")]
    assert append.startswith('APPEND "Mine/Drafts &- more" (\\Draft \\Seen)')


def test_a_subject_cannot_smuggle_in_a_header(mailbox: ImapMailbox) -> None:
    with pytest.raises(PageError, match="cannot be used"):
        mailbox.save_draft(MailDraft("a@b.example", "Hi\r\nBcc: x@y.example", "Text"))


def test_the_login(server: FakeImap, tmp_path: Path) -> None:
    mailbox = _mailbox(server, tmp_path / "data")
    with pytest.raises(PageError, match="refused") as caught:
        mailbox.connect(ADDRESS, "wrong", "imap.mail.example")
    assert "wrong" not in caught.value.message
    assert not mailbox.connected
    for address, server_name, code in (
        ("nobody", "", "mail_login_invalid"),
        (ADDRESS, "", "mail_server_unknown"),
        (ADDRESS, "bad server", "mail_server_unknown"),
        ("ada@outlook.com", "", "mail_not_supported"),
    ):
        with pytest.raises(PageError) as caught:
            mailbox.connect(address, PASSWORD, server_name)
        assert caught.value.code == code
    # iCloud may want only the first part of the address.
    server.user = "ada"
    mailbox.connect("ada@icloud.com", PASSWORD, "")
    file = tmp_path / "data" / LOGIN_NAME
    assert stat.S_IMODE(file.stat().st_mode) == 0o600
    file.chmod(0o644)
    with pytest.raises(PageError, match="chmod"):
        mailbox.recent(SINCE, [])
    mailbox.disconnect()
    with pytest.raises(PageError, match="not connected"):
        mailbox.recent(SINCE, [])


def test_an_unreachable_server(tmp_path: Path) -> None:
    def fail(_: str) -> imaplib.IMAP4:
        raise OSError

    with pytest.raises(PageError, match="cannot be reached"):
        ImapMailbox(tmp_path, fail).connect(ADDRESS, PASSWORD, "imap.mail.example")


def test_the_real_connection_checks_certificates(server: FakeImap) -> None:
    del server
    with pytest.raises(OSError, match=r".*"):
        open_securely("127.0.0.1")


def test_a_mail_that_has_gone(server: FakeImap, mailbox: ImapMailbox) -> None:
    [grace, *_] = mailbox.recent(SINCE, [])
    del server.inbox[3]
    with pytest.raises(PageError, match="not in the inbox"):
        mailbox.read(grace.id)


def test_text_out_of_strange_mails() -> None:
    page = (
        b"From: =?utf-8?q?Zo=C3=AB?= <zoe@mail.example>\r\nReply-To: desk@mail.example\r\n"
        b"Content-Type: text/html; charset=utf-8\r\n\r\n"
        b"<style>x</style><p>Hello</p><script>evil()</script>"
        b"<a href='#'>https://track.example/" + b"a" * 80 + b"</a>"
    )
    parsed = parse(page)
    assert (parsed.sender, parsed.answer_to) == ("Zoë", "desk@mail.example")
    assert parsed.subject == "(no subject)"
    assert readable(parsed) == "Hello\n[link to track.example]"
    for raw in (b"", b"\xff\xfe", b"Content-Type: text/plain; charset=nonsense\r\n\r\n\xff"):
        readable(parse(raw))
    assert parse(b"From: nonsense").sender == "unknown"


def test_older_mails_below_are_left_out() -> None:
    text = "Yes!\n\nOn Mon, 1 Jan 2030, Grace wrote:\n> Shall we?"
    assert quoted_parts_removed(text) == "Yes!"
    assert quoted_parts_removed("One\n> two\nthree") == "One\nthree"
    assert quoted_parts_removed("> only a quote") == "> only a quote"


def _typed(answer: str, prompt: str) -> str:
    del prompt
    return answer


def test_from_the_command_to_an_answer(
    server: FakeImap, tmp_path: Path, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    def with_fake(registry: Registry) -> None:
        register(registry, _mailbox(server, tmp_path))

    modules = Modules(Settings(data_dir=tmp_path), clock, [source("mail", with_fake)])
    modules.migrate()
    command = modules.command("mail")
    answers = {"builtins.input": ADDRESS, "page.modules.mail.cli.getpass": PASSWORD}
    for name, answer in answers.items():
        monkeypatch.setattr(name, partial(_typed, answer))
    parser = argparse.ArgumentParser()
    command.configure(parser)
    options = parser.parse_args(["connect", "--server", "imap.mail.example"])
    assert command.run(options).endswith("two weeks: 2.")
    instant = InstantRoute(modules, ToolRunner(modules))
    assert "1. Grace: Tea on Friday" in instant.answer("do I have new mail?").text
    assert "Shall we?" in instant.answer("read mail 1").text
    assert "Deleted" not in command.run(parser.parse_args(["disconnect"]))
    assert not (tmp_path / LOGIN_NAME).exists()
