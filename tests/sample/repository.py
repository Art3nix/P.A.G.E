from page.core.clock import from_storage, to_storage
from page.core.db import Database
from sample.models import Greeting


class SqliteGreetings:
    def __init__(self, database: Database) -> None:
        self._database = database

    def save(self, greeting: Greeting) -> None:
        with self._database.write() as connection:
            connection.execute(
                "INSERT INTO sample_greetings (text, created_at) VALUES (?, ?)",
                (greeting.text, to_storage(greeting.created_at)),
            )

    def all(self) -> list[Greeting]:
        with self._database.read() as connection:
            rows = connection.execute("SELECT text, created_at FROM sample_greetings ORDER BY id")
            return [
                Greeting(text=row["text"], created_at=from_storage(row["created_at"]))
                for row in rows
            ]
