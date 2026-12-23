"""Who to ask to cover a shift, and in what order (spec 001, section 3.2).

This is plain arithmetic on purpose: no database, no model. It gives the same
answer every time, costs nothing to run, and can say why it ranked someone
where it did.
"""

from dataclasses import dataclass
from uuid import UUID

WEIGHT_WORKED_BEFORE = 35
WEIGHT_RELIABILITY = 30
WEIGHT_AREA = 25
WEIGHT_LANGUAGE = 10


@dataclass(frozen=True)
class Need:
    """What the shift requires."""

    shift_type: str  # "day" or "night"
    caregiver_gender: str  # "female", "male" or "any"
    pincode: str | None
    family_language: str
    quiet_hours: bool  # is it between 10 pm and 6 am right now?


@dataclass(frozen=True)
class Candidate:
    id: UUID
    gender: str
    shift_types: tuple[str, ...]
    reliability: float  # 0 to 1
    pincode: str | None
    language: str
    urgent_offers: bool  # agreed to be contacted at night
    worked_with_client: bool
    busy: bool  # has another shift overlapping this one
    already_involved: bool  # cancelled this shift, or was already asked about it
    chat_held: bool = False  # the owner has taken over their chat
    # Decides the order between people with the same score. Database ids are
    # random, so something stable (the phone number) keeps a run repeatable.
    tie_break: str = ""


@dataclass(frozen=True)
class Ranked:
    candidate_id: UUID
    score: float
    reason: str


def excluded(need: Need, candidate: Candidate) -> str | None:
    """Why this person must not be asked, or None if they may be."""
    if candidate.already_involved:
        return "already asked, or cancelled this shift"
    if candidate.busy:
        return "working another shift then"
    if candidate.chat_held:
        return "the owner is talking to them"
    if need.caregiver_gender != "any" and candidate.gender != need.caregiver_gender:
        return f"client asked for a {need.caregiver_gender} caregiver"
    if need.shift_type not in candidate.shift_types:
        return f"does not work {need.shift_type} shifts"
    if need.quiet_hours and not candidate.urgent_offers:
        return "has not agreed to night-time offers"
    return None


def rank(need: Need, candidates: list[Candidate]) -> list[Ranked]:
    """Everyone who may be asked, best first. Ties are broken by id, so the
    order never depends on the order the candidates arrived in."""
    allowed = [c for c in candidates if excluded(need, c) is None]
    allowed.sort(key=lambda c: (-_score(need, c).score, c.tie_break, str(c.id)))
    return [_score(need, c) for c in allowed]


def _score(need: Need, candidate: Candidate) -> Ranked:
    score = WEIGHT_RELIABILITY * candidate.reliability
    reasons = [f"reliability {candidate.reliability:.0%}"]

    if candidate.worked_with_client:
        score += WEIGHT_WORKED_BEFORE
        reasons.insert(0, "has worked with this client")

    area = _area_match(need.pincode, candidate.pincode)
    score += WEIGHT_AREA * area
    if area == 1:
        reasons.append("same area")
    elif area > 0:
        reasons.append("neighbouring area")

    if _speaks(candidate.language, need.family_language):
        score += WEIGHT_LANGUAGE
        reasons.append(f"speaks {need.family_language}")

    return Ranked(candidate.id, round(score, 2), ", ".join(reasons))


def _area_match(client: str | None, caregiver: str | None) -> float:
    """1 for the same pin code, 0.5 for a neighbouring one, else 0.

    "Neighbouring" means the first five digits match, which in practice means
    the next delivery office along. It avoids needing a maps service.
    """
    if not client or not caregiver:
        return 0
    if client == caregiver:
        return 1
    return 0.5 if client[:5] == caregiver[:5] else 0


def _speaks(caregiver: str, family: str) -> bool:
    # A Hinglish speaker gets by with both Hindi and English speakers.
    return caregiver == family or "hinglish" in (caregiver, family)
