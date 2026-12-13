"""A minimal stand-in for real caregivers, so the sandbox has someone to ask.

When a sandbox sends an offer, this schedules a reply from that caregiver: some
say yes, some say no, some never answer. The reply comes in through the same
gateway a real message would.

This is deliberately small. The full simulator, with personas and injected
faults, is a later piece of work.
"""

import hashlib
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import gateway, jobs, tenants
from kinshift.jobs import Job

# (share of people, what they say). The rest stay silent.
REPLIES = [
    (0.40, {"hinglish": "Haan, aa jaungi", "english": "Yes, I can come", "hindi": "हाँ, आ जाऊँगी"}),
    (0.25, {"hinglish": "Nahi ho payega", "english": "No, sorry", "hindi": "नहीं हो पाएगा"}),
    (0.08, {"hinglish": "Haan par 9 baje ke baad", "english": "Yes but only after 9",
            "hindi": "हाँ पर 9 बजे के बाद"}),
]
MIN_DELAY_SECONDS, MAX_DELAY_SECONDS = 90, 14 * 60


def _dice(offer_id: UUID) -> tuple[float, float]:
    """Two numbers between 0 and 1, fixed for a given offer, so a run can be repeated."""
    digest = hashlib.sha256(offer_id.bytes).digest()
    return digest[0] / 255, digest[1] / 255


async def on_offer_sent(conn: AsyncConnection, tenant_id: UUID, offer_id: UUID) -> None:
    if not (await tenants.settings(conn, tenant_id)).get("simulate_replies"):
        return
    _, wait = _dice(offer_id)
    delay = MIN_DELAY_SECONDS + wait * (MAX_DELAY_SECONDS - MIN_DELAY_SECONDS)
    await jobs.enqueue(conn, tenant_id, "sim_reply", {"offer_id": str(offer_id)},
                       delay_seconds=delay)


async def sim_reply(conn: AsyncConnection, job: Job) -> None:
    offer_id = UUID(job.payload["offer_id"])
    row = (
        await conn.execute(
            text(
                """
                SELECT o.caregiver_id, o.status, p.language,
                    EXISTS (SELECT 1 FROM conversations c
                            WHERE c.person_id = o.caregiver_id AND c.channel = 'web') AS human
                FROM offers o JOIN people p ON p.id = o.caregiver_id
                WHERE o.id = :o
                """
            ),
            {"o": offer_id},
        )
    ).first()
    # A visitor who has chatted as this caregiver is playing them; stay out of the way.
    if row is None or row.status != "sent" or row.human:
        return

    choice, _ = _dice(offer_id)
    for share, texts in REPLIES:
        if choice < share:
            await gateway.receive(
                conn,
                gateway.Inbound(
                    tenant_id=job.tenant_id, person_id=row.caregiver_id, channel="sim",
                    external_conversation_id=str(row.caregiver_id),
                    external_message_id=f"sim-{offer_id}",
                    body=texts.get(row.language, texts["hinglish"]),
                ),
            )
            return
        choice -= share
