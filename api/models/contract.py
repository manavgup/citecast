"""What every language model must do. Nothing here names a service."""

from dataclasses import dataclass
from typing import Any, Protocol


class ModelError(Exception):
    """The message is shown to people and logged, so it never holds a key, a prompt or a reply."""


class NoModelError(ModelError):
    """No model is set. The app works without one."""


class SettingsError(ModelError):
    """A setting is missing or makes no sense."""


class UnreachableError(ModelError):
    """No answer, or none in time. Trying again can help."""


class BusyError(UnreachableError):
    """The service asked us to wait, or has a problem of its own."""


class CertificateError(ModelError):
    """The service, or a company proxy, showed a certificate that we do not trust."""


class KeyRefusedError(ModelError):
    pass


class UnknownModelError(ModelError):
    pass


class RefusedError(ModelError):
    """The service understood us and said no. Trying again does not help."""


class BadReplyError(ModelError):
    """The reply is not what we asked for."""


@dataclass(frozen=True)
class About:
    provider: str
    model: str
    host: str  # where text is sent: the host name only. Empty if it stays on this machine
    test: bool = False  # canned replies, so what it writes is only an example


@dataclass(frozen=True)
class ModelRequest:
    task: str  # a short name for logs, and for the fake model
    rules: str  # our own instructions, and nothing else
    data: dict[str, Any]  # text from documents and people. Never instructions
    shape: dict[str, Any]  # the JSON schema of the reply
    seconds: float
    # The refused reply and what was wrong with it, when we ask a second time.
    refused: tuple[str, str] | None = None


class Model(Protocol):
    def about(self) -> About: ...

    def complete(self, request: ModelRequest) -> str:
        """The text of the reply. It is not checked yet."""
        ...


class EmbeddingModel(Protocol):
    """Turns text into numbers that are close together when the meaning is."""

    def about(self) -> About: ...

    def embed(self, texts: list[str], seconds: float) -> list[list[float]]: ...
