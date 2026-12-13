"""Spec 001, section 3.2: who may be asked, and in what order."""

from dataclasses import replace
from uuid import UUID

from kinshift.ranking import Candidate, Need, rank

NEED = Need(shift_type="night", caregiver_gender="female", pincode="122016",
            family_language="hinglish", quiet_hours=False)


def person(n: int, **changes) -> Candidate:
    base = Candidate(
        id=UUID(int=n), gender="female", shift_types=("day", "night"), reliability=0.8,
        pincode="122099", language="english", urgent_offers=False,
        worked_with_client=False, busy=False, already_involved=False,
    )
    return replace(base, **changes)


def ids(ranked) -> list[int]:
    return [r.candidate_id.int for r in ranked]


def test_check_2_people_who_fail_a_hard_rule_are_never_asked() -> None:
    candidates = [
        person(1),
        person(2, already_involved=True),       # cancelled this shift, or already asked
        person(3, busy=True),                   # working another shift then
        person(4, gender="male"),               # the client wants a female caregiver
        person(5, shift_types=("day",)),        # does not work nights
    ]
    assert ids(rank(NEED, candidates)) == [1]


def test_check_2_a_male_caregiver_is_fine_when_the_client_has_no_preference() -> None:
    need = replace(NEED, caregiver_gender="any")
    assert ids(rank(need, [person(4, gender="male")])) == [4]


def test_check_2_at_night_only_people_who_opted_in_to_urgent_offers_are_asked() -> None:
    need = replace(NEED, quiet_hours=True)
    candidates = [person(1), person(2, urgent_offers=True)]
    assert ids(rank(need, candidates)) == [2]


def test_check_16_having_worked_with_the_client_ranks_higher() -> None:
    ranked = rank(NEED, [person(1), person(2, worked_with_client=True)])
    assert ids(ranked) == [2, 1]
    assert "worked with this client" in ranked[0].reason


def test_check_16_each_factor_raises_the_score() -> None:
    need = replace(NEED, family_language="hindi")
    plain = person(1)                           # speaks English only
    better = [
        person(2, reliability=0.95),
        person(3, pincode="122016"),            # same pin code as the client
        person(4, language="hindi"),            # speaks the family's language
    ]
    for candidate in better:
        assert ids(rank(need, [plain, candidate]))[0] == candidate.id.int


def test_a_hinglish_speaker_counts_as_speaking_the_familys_language() -> None:
    need = replace(NEED, family_language="hindi")
    ranked = rank(need, [person(1), person(2, language="hinglish")])
    assert ids(ranked) == [2, 1]


def test_a_neighbouring_pin_code_scores_between_same_and_far() -> None:
    same, near, far = person(1, pincode="122016"), person(2, pincode="122017"), person(3)
    assert ids(rank(NEED, [far, near, same])) == [1, 2, 3]


def test_check_16_everyone_ranked_gets_a_reason() -> None:
    ranked = rank(NEED, [person(1), person(2, worked_with_client=True, pincode="122016")])
    assert all(r.reason for r in ranked)


def test_equal_candidates_come_out_in_a_stable_order() -> None:
    candidates = [person(3), person(1), person(2)]
    assert ids(rank(NEED, candidates)) == ids(rank(NEED, list(reversed(candidates)))) == [1, 2, 3]
