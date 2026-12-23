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
    "offer_again": {
        "hinglish": "Namaste {name} ji, {when} ki {type} shift phir se khaali hai "
                    "({client}, {area}). Kya aap aa sakte hain? Haan ya Na likh dijiye.",
        "english": "Hello {name}, the {type} shift starting {when} is open again "
                   "({client}, {area}). Can you take it? Please reply Yes or No.",
        "hindi": "नमस्ते {name} जी, {when} की {type} शिफ्ट फिर से खाली है ({client}, {area})। "
                 "क्या आप आ सकते हैं? हाँ या ना लिख दीजिए।",
    },
    "confirmed": {
        "hinglish": "Dhanyavaad {name} ji. {when} ki shift aapki hai: {client}, {area}.",
        "english": "Thank you {name}, the shift starting {when} is yours: {client}, {area}.",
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
        "english": "Thank you {name}, please send a message when you arrive.",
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
        "english": "Understood {name}, you have been taken off the shift starting {when}.",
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
    "assigned": {
        "hinglish": "Namaste {name} ji, coordinator ne aapko {when} ki shift di hai: "
                    "{client}, {area}. Agar aap nahi aa sakte to turant bata dijiye.",
        "english": "Hello {name}, the coordinator has booked you for the shift starting {when}: "
                   "{client}, {area}. If you cannot come, please reply straight away.",
        "hindi": "नमस्ते {name} जी, कोऑर्डिनेटर ने आपको {when} की शिफ्ट दी है: {client}, {area}। "
                 "अगर आप नहीं आ सकते तो तुरंत बता दीजिए।",
    },
    "condition_turned_down": {
        "hinglish": "Maaf kijiye {name} ji, {when} ki shift is baar aapki shart par nahi "
                    "ho payegi. Dhanyavaad.",
        "english": "Sorry {name}, the shift starting {when} cannot be arranged on those terms "
                   "this time. Thank you.",
        "hindi": "माफ़ कीजिए {name} जी, {when} की शिफ्ट इस बार आपकी शर्त पर नहीं हो पाएगी। "
                 "धन्यवाद।",
    },
    "family_replacement_details": {
        "hinglish": "Namaste, {when} ki shift ke liye ab {caregiver} ji aa rahe hain. "
                    "Coordinator aapse baaki jaankari confirm karenge.",
        "english": "Hello, {caregiver} will now cover the shift starting {when}. "
                   "The coordinator will confirm the details with you.",
        "hindi": "नमस्ते, {when} की शिफ्ट के लिए अब {caregiver} जी आ रहे हैं। "
                 "कोऑर्डिनेटर आपसे बाकी जानकारी कन्फ़र्म करेंगे।",
    },
    "family_unfilled": {
        "hinglish": "Namaste, {when} ki shift ke liye hum caregiver ka intezaam nahi kar paaye. "
                    "Coordinator aapko call karenge.",
        "english": "Hello, we could not arrange a caregiver for the shift starting {when}. "
                   "The coordinator will call you.",
        "hindi": "नमस्ते, {when} की शिफ्ट के लिए हम केयरगिवर का इंतज़ाम नहीं कर पाए। "
                 "कोऑर्डिनेटर आपको कॉल करेंगे।",
    },
    "family_replacement": {
        "hinglish": "Namaste, {when} ki shift ke liye ab {caregiver} ji aa rahe hain.",
        "english": "Hello, {caregiver} will now cover the shift starting {when}.",
        "hindi": "नमस्ते, {when} की शिफ्ट के लिए अब {caregiver} जी आ रहे हैं।",
    },
    # --- the front desk (spec 005). A reply is one or more of these, in order.
    "desk_hello": {
        "hinglish": "Namaste, likhne ke liye dhanyavaad.",
        "english": "Hello, thank you for writing in.",
        "hindi": "नमस्ते, लिखने के लिए धन्यवाद।",
    },
    "desk_ask_hours": {
        "hinglish": "Caregiver kab chahiye: din mein (12 ghante), raat mein (12 ghante), "
                    "ya poore 24 ghante?",
        "english": "When do you need a caregiver: in the day (12 hours), at night (12 hours), "
                   "or for all 24 hours?",
        "hindi": "केयरगिवर कब चाहिए: दिन में (12 घंटे), रात में (12 घंटे), या पूरे 24 घंटे?",
    },
    "desk_ask_area": {
        "hinglish": "Caregiver kis ilaake mein chahiye? Apna sector ya colony likh dijiye.",
        "english": "Which area is the care needed in? Please write your sector or colony.",
        "hindi": "केयरगिवर किस इलाके में चाहिए? अपना सेक्टर या कॉलोनी लिख दीजिए।",
    },
    "desk_ask_start": {
        "hinglish": "Kis tareekh se shuru karna hai?",
        "english": "From which date should the care start?",
        "hindi": "किस तारीख से शुरू करना है?",
    },
    "desk_ask_who": {
        "hinglish": "Dekhbhaal kiske liye chahiye? Jaise pitaji, mataji, pati ya patni, "
                    "ya khud ke liye.",
        "english": "Who is the care for? For example your father, your mother, your husband "
                   "or wife, or yourself.",
        "hindi": "देखभाल किसके लिए चाहिए? जैसे पिताजी, माताजी, पति या पत्नी, या खुद के लिए।",
    },
    "desk_ask_preference": {
        "hinglish": "Kya aapko mahila ya purush caregiver chahiye, ya koi bhi chalega?",
        "english": "Would you prefer a woman or a man as the caregiver, or is either fine?",
        "hindi": "क्या आपको महिला या पुरुष केयरगिवर चाहिए, या कोई भी चलेगा?",
    },
    # Rule 21: {amount} is always a line of the agency's rate card.
    "desk_price_day": {
        "hinglish": "Din ke 12 ghante ka rate {amount} roz ka hai.",
        "english": "The rate for 12 hours in the day is {amount} a day.",
        "hindi": "दिन के 12 घंटे का रेट {amount} रोज़ का है।",
    },
    "desk_price_night": {
        "hinglish": "Raat ke 12 ghante ka rate {amount} roz ka hai.",
        "english": "The rate for 12 hours at night is {amount} a day.",
        "hindi": "रात के 12 घंटे का रेट {amount} रोज़ का है।",
    },
    "desk_price_full": {
        "hinglish": "Poore 24 ghante ka rate {amount} roz ka hai.",
        "english": "The rate for all 24 hours is {amount} a day.",
        "hindi": "पूरे 24 घंटे का रेट {amount} रोज़ का है।",
    },
    "desk_offer_times": {
        "hinglish": "Coordinator aapko call karke baaki baat karenge. Kaun sa samay theek "
                    "rahega: 1) {first} ya 2) {second}? 1 ya 2 likh dijiye.",
        "english": "The coordinator will call you to arrange the rest. Which time suits you: "
                   "1) {first} or 2) {second}? Please reply 1 or 2.",
        "hindi": "कोऑर्डिनेटर आपको कॉल करके बाकी बात करेंगे। कौन सा समय ठीक रहेगा: "
                 "1) {first} या 2) {second}? 1 या 2 लिख दीजिए।",
    },
    "desk_booked": {
        "hinglish": "Dhanyavaad. Coordinator aapko {when} par call karenge.",
        "english": "Thank you. The coordinator will call you on {when}.",
        "hindi": "धन्यवाद। कोऑर्डिनेटर आपको {when} पर कॉल करेंगे।",
    },
    "desk_noted": {
        "hinglish": "Note kar liya hai. Coordinator aapko {when} par call karenge.",
        "english": "Noted. The coordinator will call you on {when}.",
        "hindi": "नोट कर लिया है। कोऑर्डिनेटर आपको {when} पर कॉल करेंगे।",
    },
    "desk_time_gone": {
        "hinglish": "Maaf kijiye, woh samay ab khaali nahi hai.",
        "english": "Sorry, that time is no longer free.",
        "hindi": "माफ़ कीजिए, वह समय अब खाली नहीं है।",
    },
    "desk_again": {
        "hinglish": "Maaf kijiye, samajh nahi aaya.",
        "english": "Sorry, I didn't understand.",
        "hindi": "माफ़ कीजिए, समझ नहीं आया।",
    },
    "desk_not_served": {
        "hinglish": "Maaf kijiye, hum abhi sirf in ilaakon mein seva dete hain: {areas}. "
                    "Aapke ilaake mein abhi seva nahi hai.",
        "english": "Sorry, we only serve these areas at present: {areas}. "
                   "We do not cover your area yet.",
        "hindi": "माफ़ कीजिए, हम अभी सिर्फ़ इन इलाकों में सेवा देते हैं: {areas}। "
                 "आपके इलाके में अभी सेवा नहीं है।",
    },
    # The hand-over sentences (section 3.6). Rule 22: the first one never changes.
    "desk_emergency": {
        "hinglish": "Yeh emergency lag rahi hai. Kripya abhi 112 par call kijiye. "
                    "Coordinator ko bata diya gaya hai.",
        "english": "This sounds like an emergency. Please call 112 now. "
                   "The coordinator has been told.",
        "hindi": "यह आपात स्थिति लग रही है। कृपया अभी 112 पर कॉल कीजिए। "
                 "कोऑर्डिनेटर को बता दिया गया है।",
    },
    "desk_medical": {
        "hinglish": "Hum medical salaah nahi de sakte. Kripya doctor se poochhiye. "
                    "Coordinator aapse baat karenge.",
        "english": "We cannot give medical advice. Please ask a doctor. "
                   "The coordinator will get back to you.",
        "hindi": "हम चिकित्सा सलाह नहीं दे सकते। कृपया डॉक्टर से पूछिए। "
                 "कोऑर्डिनेटर आपसे बात करेंगे।",
    },
    "desk_price_talk": {
        "hinglish": "Yeh agency ke tay rate hain. Coordinator is baare mein aapse baat karenge.",
        "english": "These are the agency's rates. The coordinator will talk to you about it.",
        "hindi": "ये एजेंसी के तय रेट हैं। कोऑर्डिनेटर इस बारे में आपसे बात करेंगे।",
    },
}


def render(key: str, language: str, **values: str) -> str:
    versions = TEMPLATES[key]
    return versions.get(language, versions["hinglish"]).format(**values)
