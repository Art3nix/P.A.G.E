"""A small IMAP server with invented mails. It knows only the commands that P.A.G.E may use."""

import re
import socketserver
import threading
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from email.message import EmailMessage

ADDRESS = "ada@mail.example"
PASSWORD = "an-invented-password"  # noqa: S105


@dataclass
class Mail:
    raw: bytes
    received_at: datetime
    seen: bool = False


def mail(sender: str, subject: str, text: str, **headers: str) -> bytes:
    message = EmailMessage()
    message["From"] = sender
    message["Subject"] = subject
    message["Message-ID"] = "<" + re.sub(r"\W", "", subject) + "@mail.example>"
    for name, value in headers.items():
        message[name.replace("_", "-")] = value
    message.set_content(text)
    return message.as_bytes()


@dataclass
class FakeImap:
    user: str = ADDRESS
    inbox: dict[int, Mail] = field(default_factory=dict[int, Mail])
    drafts: list[bytes] = field(default_factory=list[bytes])
    validity: int = 7
    commands: list[str] = field(default_factory=list[str])
    port: int = 0


class _Handler(socketserver.StreamRequestHandler):
    fake: FakeImap

    def handle(self) -> None:
        self._say("* OK ready")
        while line := self.rfile.readline().decode().strip():
            tag, _, rest = line.partition(" ")
            name = rest.split()[0].upper()
            if name == "UID":
                name = "UID " + rest.split()[1].upper()
            if name != "LOGIN":
                self.fake.commands.append(rest)
            if name == "LOGOUT":
                self._say("* BYE", f"{tag} OK done")
                return
            self._say(f"{tag} {self._answer(name, rest)}")

    def _say(self, *lines: str) -> None:
        for line in lines:
            self.wfile.write(line.encode() + b"\r\n")

    def _answer(self, name: str, rest: str) -> str:
        fake = self.fake
        match name:
            case "CAPABILITY":
                self._say("* CAPABILITY IMAP4rev1")
            case "LOGIN":
                if rest.split()[1:] != [f'"{fake.user}"', f'"{PASSWORD}"'] and rest.split()[1:] != [
                    fake.user,
                    f'"{PASSWORD}"',
                ]:
                    return "NO wrong"
            case "EXAMINE":
                self.folder = rest.split(" ", 1)[1].strip('"')
                self._say("* 1 EXISTS", f"* OK [UIDVALIDITY {fake.validity}] valid")
            case "LIST":
                self._say(r'* LIST (\HasNoChildren) "/" "INBOX"')
                self._say(r'* LIST (\HasNoChildren \Drafts) "/" "Mine/Drafts &- more"')
            case "UID SEARCH":
                if "HEADER" in rest:
                    wanted = rest.split('"')[1].encode()
                    found = [str(i + 1) for i, raw in enumerate(fake.drafts) if wanted in raw]
                else:
                    found = [str(number) for number in fake.inbox]
                self._say(" ".join(["* SEARCH", *found]))
            case "UID FETCH":
                self._fetch(rest)
            case "APPEND":
                size = int(rest.rpartition("{")[2].rstrip("}"))
                self._say("+ go on")
                fake.drafts.append(self.rfile.read(size))
                self.rfile.readline()
            case _:
                return "BAD unknown"
        return "OK done"

    def _fetch(self, rest: str) -> None:
        numbers = [int(number) for number in rest.split()[2].split(",")]
        size = re.search(r"<0\.(\d+)>", rest)
        for number in numbers:
            found = self.fake.inbox.get(number)
            if found is None:
                continue
            flags = r"FLAGS (\Seen)" if found.seen else "FLAGS ()"
            if size is None:
                self._say(f"* {number} FETCH (UID {number} {flags})")
                continue
            raw = found.raw[: int(size[1])]
            at = f"{found.received_at:%d-%b-%Y %H:%M:%S %z}"
            head = f'* {number} FETCH (INTERNALDATE "{at}" BODY[]<0> {{{len(raw)}}}\r\n'
            # Some servers say the number only after the content.
            self.wfile.write(head.encode() + raw + f" UID {number})\r\n".encode())


@contextmanager
def running(fake: FakeImap) -> Generator[FakeImap]:
    handler = type("Handler", (_Handler,), {"fake": fake})
    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler) as server:
        server.daemon_threads = True
        fake.port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield fake
        finally:
            server.shutdown()
