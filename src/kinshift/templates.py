"""Every message the system can send, in three languages.

Rule 6: nothing a model writes is ever sent. Code picks a template by the
person's language and fills in the blanks.
"""

TEMPLATES: dict[str, dict[str, str]] = {
    "offer": {
        "hinglish": "Namaste {name} ji, {when} se ek {type} shift khaali hai ({area}). "
                    "Kya aap aa sakte hain? Haan ya Na likh dijiye.",
        "english": "Hello {name}, a {type} shift starting {when} needs cover ({area}). "
                   "Can you take it? Please reply Yes or No.",
        "hindi": "नमस्ते {name} जी, {when} से एक {type} शिफ्ट खाली है ({area})। "
                 "क्या आप आ सकते हैं? हाँ या ना लिख दीजिए।",
    },
    "confirmed": {
        "hinglish": "Dhanyavaad {name} ji. {when} ki shift aapki hai: {client}, {area}.",
        "english": "Thank you {name}. The shift starting {when} is yours: {client}, {area}.",
        "hindi": "धन्यवाद {name} जी। {when} की शिफ्ट आपकी है: {client}, {area}।",
    },
    "filled": {
        "hinglish": "Dhanyavaad, yeh shift ab bhar gayi hai.",
        "english": "Thank you, this shift has now been filled.",
        "hindi": "धन्यवाद, यह शिफ्ट अब भर गई है।",
    },
    "no_longer_needed": {
        "hinglish": "Is shift ke liye ab zaroorat nahi hai. Dhanyavaad.",
        "english": "This shift no longer needs cover. Thank you.",
        "hindi": "इस शिफ्ट के लिए अब ज़रूरत नहीं है। धन्यवाद।",
    },
    "cancel_acknowledged": {
        "hinglish": "Theek hai {name} ji, {when} ki shift se aapka naam hata diya hai.",
        "english": "Understood {name}. You have been taken off the shift starting {when}.",
        "hindi": "ठीक है {name} जी, {when} की शिफ्ट से आपका नाम हटा दिया है।",
    },
    "clarify": {
        "hinglish": "Maaf kijiye, samajh nahi aaya. Kripya saaf shabdon mein dobara likhiye.",
        "english": "Sorry, I didn't understand. Could you say that again in a few plain words?",
        "hindi": "माफ़ कीजिए, समझ नहीं आया। कृपया साफ़ शब्दों में दोबारा लिखिए।",
    },
    "coordinator_will_reply": {
        "hinglish": "Aapka message mil gaya hai. Coordinator aapse jald baat karenge.",
        "english": "We have your message. The coordinator will get back to you soon.",
        "hindi": "आपका संदेश मिल गया है। कोऑर्डिनेटर आपसे जल्द बात करेंगे।",
    },
    "family_replacement": {
        "hinglish": "Namaste, {when} ki shift ke liye ab {caregiver} ji aa rahe hain.",
        "english": "Hello, {caregiver} will now cover the shift starting {when}.",
        "hindi": "नमस्ते, {when} की शिफ्ट के लिए अब {caregiver} जी आ रहे हैं।",
    },
}


def render(key: str, language: str, **values: str) -> str:
    versions = TEMPLATES[key]
    return versions.get(language, versions["hinglish"]).format(**values)
