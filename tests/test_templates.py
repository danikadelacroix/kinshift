"""The wording of what Kinshift sends."""

import pytest

from kinshift import templates

# Demo people are shown as a first name and an initial, so a name can end in a
# full stop. Found on the live site, 22 Dec 2026: "Thank you Jyoti X.. The shift..."
BLANKS = {
    "name": "Jyoti X.", "caregiver": "Jyoti X.", "client": "Mrs Malhotra",
    "area": "Palam Vihar", "when": "22 Dec, 8:00 am", "type": "day",
    # The front desk's blanks (spec 005).
    "amount": "₹1,000", "first": "22 Dec, 6:00 pm", "second": "22 Dec, 6:30 pm",
    "areas": "Sector 14, Palam Vihar",
    # The recruiter's blanks (spec 008): two lists and one of the agency's situations.
    "skills": "1) Bathing, 2) Feeding", "example": "Sector 14",
    "situation": "The person you care for falls and cannot get up. What do you do?",
    # The care coordinator's blank (spec 010): a time of day.
    "time": "8:05 am",
    "arrived": "8:05 am",
    "left": "7:55 pm",
    "end": "8:00 pm",
}
EVERY = [(key, language) for key, versions in templates.TEMPLATES.items() for language in versions]


@pytest.mark.parametrize("key,language", EVERY)
def test_a_name_ending_in_an_initial_does_not_double_the_full_stop(key, language):
    text = templates.render(key, language, **BLANKS)
    assert ".." not in text and ".।" not in text, text
