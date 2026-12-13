"""Channel adapters: how a message physically leaves the system.

Week 1 has two channels and neither needs a network call:

- web: the sandbox chat in the browser, which reads its messages from the API.
- sim: simulated people, driven by the simulator.

Telegram and WhatsApp adapters will be added here later. Each will carry that
channel's own rules (for example, WhatsApp's pre-approved templates).
"""

from collections.abc import Awaitable, Callable

Sender = Callable[[str, str], Awaitable[None]]


async def _deliver_in_app(external_id: str, body: str) -> None:
    """Nothing to push: the recipient reads the message from our own database."""


SENDERS: dict[str, Sender] = {
    "web": _deliver_in_app,
    "sim": _deliver_in_app,
}


async def send(channel: str, external_id: str, body: str) -> None:
    sender = SENDERS.get(channel)
    if sender is None:
        raise LookupError(f"no sender for channel {channel!r}")
    await sender(external_id, body)
