"""Every message the system can send, in three languages.

Rule 6: nothing a model writes is ever sent. Code picks a template by the
person's language and fills in the blanks.
"""

TEMPLATES: dict[str, dict[str, str]] = {
    "offer": {
        "hinglish": "Namaste {name} ji, {when} se ek {type} shift khaali hai ({client}, {area}). "
                    "Kya aap aa sakte hain? Haan ya Na likh dijiye.",
        "english": "Hello {name}, a {type} shift starting {when} needs cover ({client}, {area}). "
                   "Can you take it? Please reply Yes or No.",
        "hindi": "नमस्ते {name} जी, {when} से एक {type} शिफ्ट खाली है ({client}, {area})। "
                 "क्या आप आ सकते हैं? हाँ या ना लिख दीजिए।",
    },
    "confirmed": {
        "hinglish": "Dhanyavaad {name} ji. {when} ki shift aapki hai: {client}, {area}.",
        "english": "Thank you {name}. The shift starting {when} is yours: {client}, {area}.",
        "hindi": "धन्यवाद {name} जी। {when} की शिफ्ट आपकी है: {client}, {area}।",
    },
    "filled": {
        "hinglish": "Dhanyavaad, {when} ki shift ab bhar gayi hai.",
        "english": "Thank you, the shift starting {when} has now been filled.",
        "hindi": "धन्यवाद, {when} की शिफ्ट अब भर गई है।",
    },
    "no_longer_needed": {
        "hinglish": "{when} ki shift ke liye ab zaroorat nahi hai. Dhanyavaad.",
        "english": "The shift starting {when} no longer needs cover. Thank you.",
        "hindi": "{when} की शिफ्ट के लिए अब ज़रूरत नहीं है। धन्यवाद।",
    },
    "clashes_with_your_shift": {
        "hinglish": "Maaf kijiye, yeh shift aapki doosri shift ke bahut paas hai, "
                    "isliye aapko nahi di ja sakti.",
        "english": "Sorry, this shift is too close to another shift of yours, "
                   "so it cannot be given to you.",
        "hindi": "माफ़ कीजिए, यह शिफ्ट आपकी दूसरी शिफ्ट के बहुत पास है, "
                 "इसलिए आपको नहीं दी जा सकती।",
    },
    "reminder": {
        "hinglish": "Namaste {name} ji, yaad dila rahe hain: {when} se aapki shift hai "
                    "({client}, {area}). Aa rahe hain to Haan likh dijiye.",
        "english": "Hello {name}, a reminder: your shift starts {when} ({client}, {area}). "
                   "Please reply Yes if you are coming.",
        "hindi": "नमस्ते {name} जी, याद दिला रहे हैं: {when} से आपकी शिफ्ट है "
                 "({client}, {area})। आ रहे हैं तो हाँ लिख दीजिए।",
    },
    "reminder_confirmed": {
        "hinglish": "Dhanyavaad {name} ji. Pahunchne par ek message kar dijiye.",
        "english": "Thank you {name}. Please send a message when you arrive.",
        "hindi": "धन्यवाद {name} जी। पहुँचने पर एक संदेश कर दीजिए।",
    },
    "being_covered": {
        "hinglish": "{name} ji, aapki {when} ki shift ke liye ab kisi aur ko dhoondh rahe hain. "
                    "Agar aap aa rahe hain to turant Haan likhiye.",
        "english": "{name}, we are now looking for someone else for your shift starting {when}. "
                   "If you are still coming, reply Yes straight away.",
        "hindi": "{name} जी, आपकी {when} की शिफ्ट के लिए अब किसी और को ढूँढ रहे हैं। "
                 "अगर आप आ रहे हैं तो तुरंत हाँ लिखिए।",
    },
    "shift_returned": {
        "hinglish": "Theek hai {name} ji, {when} ki shift aapki hi hai.",
        "english": "All right {name}, the shift starting {when} is still yours.",
        "hindi": "ठीक है {name} जी, {when} की शिफ्ट आपकी ही है।",
    },
    "shift_covered": {
        "hinglish": "{name} ji, {when} ki shift ab kisi aur ko de di gayi hai. "
                    "Coordinator aapse baat karenge.",
        "english": "{name}, the shift starting {when} has been given to someone else. "
                   "The coordinator will speak to you.",
        "hindi": "{name} जी, {when} की शिफ्ट अब किसी और को दे दी गई है। "
                 "कोऑर्डिनेटर आपसे बात करेंगे।",
    },
    "checked_in": {
        "hinglish": "Dhanyavaad {name} ji, aapki haazri lag gayi hai.",
        "english": "Thank you {name}, you are checked in.",
        "hindi": "धन्यवाद {name} जी, आपकी हाज़िरी लग गई है।",
    },
    "too_early": {
        "hinglish": "{name} ji, shift shuru hone mein abhi time hai. Pahunchne par message kijiye.",
        "english": "{name}, the shift has not started yet. Please message when you arrive.",
        "hindi": "{name} जी, शिफ्ट शुरू होने में अभी समय है। पहुँचने पर संदेश कीजिए।",
    },
    "checked_out": {
        "hinglish": "Dhanyavaad {name} ji, shift poori ho gayi.",
        "english": "Thank you {name}, the shift is complete.",
        "hindi": "धन्यवाद {name} जी, शिफ्ट पूरी हो गई।",
    },
    "family_no_show": {
        "hinglish": "Namaste, {when} ki shift ke liye caregiver abhi tak nahi pahunche hain. "
                    "Hum turant doosra intezaam kar rahe hain.",
        "english": "Hello, the caregiver for the shift starting {when} has not arrived yet. "
                   "We are arranging a replacement right away.",
        "hindi": "नमस्ते, {when} की शिफ्ट के लिए केयरगिवर अभी तक नहीं पहुँचे हैं। "
                 "हम तुरंत दूसरा इंतज़ाम कर रहे हैं।",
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
