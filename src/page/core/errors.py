"""The one error type that is safe to show to the owner or the model."""


class PageError(Exception):
    """An expected failure.

    `code` is stable and may be logged. `message` is for people: it must be short and must not
    contain secrets. It is never logged, because it may name the owner's data.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
