"""A capability is one tool of a source, independent of the interface that exposes it."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from thalamus.core.envelope import Envelope

Handler = Callable[..., Awaitable[Envelope]]


@dataclass(frozen=True)
class Capability:
    """The handler's signature (type hints, defaults) becomes the tool's input schema."""

    name: str  # full tool name, e.g. "hindsight_recall"
    description: str  # tool-specific text; the interface prepends the source purpose
    # the right a call needs: "<source>:read" or "<source>:write"; "" for memory_search_all
    # (it checks each source's right)
    scope: str
    handler: Handler
    timeout: float  # seconds; the interface ends a call after it (a ticket keeps waiting for a slow one)
