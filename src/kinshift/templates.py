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
    # The recruiter (spec 008). Rule 39: none of these tells a decision, or
    # promises work, pay or a date. Rule 42: the first one says what this chat is.
    "recruit_hello": {
        "hinglish": "Namaste. Yeh agency ki automatic chat hai. Aapke jawab agency ke ek vyakti "
                    "padhenge, aur faisla wahi karenge. Kuch sawaal hain.",
        "english": "Hello. This is the agency's automated chat. A person at the agency reads "
                   "your answers, and that person decides. There are a few questions.",
        "hindi": "नमस्ते। यह एजेंसी की ऑटोमैटिक चैट है। आपके जवाब एजेंसी के एक व्यक्ति पढ़ेंगे, "
                 "और फ़ैसला वही करेंगे। कुछ सवाल हैं।",
    },
    "recruit_ask_experience": {
        "hinglish": "Aapko mareezon ya buzurgon ki dekhbhaal ke kaam ka kitne saal ka anubhav hai?",
        "english": "How many years have you worked caring for patients or elderly people?",
        "hindi": "आपको मरीज़ों या बुज़ुर्गों की देखभाल के काम का कितने साल का अनुभव है?",
    },
    "recruit_again_experience": {
        "hinglish": "Maaf kijiye, samajh nahi aaya. Kitne saal ka anubhav hai? Sirf number likh "
                    "dijiye, jaise 5. Naye hain to 0.",
        "english": "Sorry, I didn't understand. How many years of experience? Just the number, "
                   "like 5. If you are new, write 0.",
        "hindi": "माफ़ कीजिए, समझ नहीं आया। कितने साल का अनुभव है? सिर्फ़ नंबर लिख दीजिए, "
                 "जैसे 5। नए हैं तो 0।",
    },
    "recruit_ask_skills": {
        "hinglish": "Inme se kaun sa kaam aapne kiya hai? {skills}. Number likh dijiye, ya "
                    "\"koi nahi\".",
        "english": "Which of these have you done? {skills}. Reply with the numbers, or \"none\".",
        "hindi": "इनमें से कौन सा काम आपने किया है? {skills}। नंबर लिख दीजिए, या \"कोई नहीं\"।",
    },
    "recruit_again_skills": {
        "hinglish": "Maaf kijiye, samajh nahi aaya. Jo kaam kiye hain unke number likh dijiye, "
                    "jaise \"1 aur 3\". Koi nahi kiya to \"koi nahi\".",
        "english": "Sorry, I didn't understand. Write the numbers of the ones you have done, "
                   "like \"1 and 3\". If none, write \"none\".",
        "hindi": "माफ़ कीजिए, समझ नहीं आया। जो काम किए हैं उनके नंबर लिख दीजिए, जैसे "
                 "\"1 और 3\"। कोई नहीं किया तो \"कोई नहीं\"।",
    },
    "recruit_ask_areas": {
        "hinglish": "Aap in mein se kin ilaakon mein kaam kar sakte hain? {areas}.",
        "english": "Which of these areas can you work in? {areas}.",
        "hindi": "आप इनमें से किन इलाकों में काम कर सकते हैं? {areas}।",
    },
    "recruit_again_areas": {
        "hinglish": "Maaf kijiye, samajh nahi aaya. Ilaake ka naam likh dijiye, jaise "
                    "\"{example}\". Koi nahi to \"koi nahi\".",
        "english": "Sorry, I didn't understand. Write the name of the area, like "
                   "\"{example}\". If none, write \"none\".",
        "hindi": "माफ़ कीजिए, समझ नहीं आया। इलाके का नाम लिख दीजिए, जैसे \"{example}\"। "
                 "कोई नहीं तो \"कोई नहीं\"।",
    },
    "recruit_ask_shifts": {
        "hinglish": "Aap kaun si shift kar sakte hain: din ki, raat ki, ya poore 24 ghante ki? "
                    "Ek se zyada bhi likh sakte hain.",
        "english": "Which shifts can you work: day, night, or a full 24 hours? You can name "
                   "more than one.",
        "hindi": "आप कौन सी शिफ्ट कर सकते हैं: दिन की, रात की, या पूरे 24 घंटे की? "
                 "एक से ज़्यादा भी लिख सकते हैं।",
    },
    "recruit_again_shifts": {
        "hinglish": "Maaf kijiye, samajh nahi aaya. Din, raat ya 24 ghante likh dijiye, jaise "
                    "\"din aur raat\".",
        "english": "Sorry, I didn't understand. Write day, night or 24 hours, like "
                   "\"day and night\".",
        "hindi": "माफ़ कीजिए, समझ नहीं आया। दिन, रात या 24 घंटे लिख दीजिए, जैसे "
                 "\"दिन और रात\"।",
    },
    # The pay question and its second form name no amount (check 168).
    "recruit_ask_pay": {
        "hinglish": "Aap kitni tankhwah ki ummeed rakhte hain? Rakam likhiye, aur bataiye ki "
                    "ek shift ki hai ya poore mahine ki.",
        "english": "What pay do you expect? Write the amount, and say whether it is for one "
                   "shift or for a month.",
        "hindi": "आप कितनी तनख़्वाह की उम्मीद रखते हैं? रकम लिखिए, और बताइए कि एक शिफ्ट की है "
                 "या पूरे महीने की।",
    },
    "recruit_again_pay": {
        "hinglish": "Maaf kijiye, samajh nahi aaya. Sirf rakam likh dijiye, aur saath mein "
                    "\"mahina\" ya \"shift\".",
        "english": "Sorry, I didn't understand. Just write the amount, and \"month\" or "
                   "\"shift\" with it.",
        "hindi": "माफ़ कीजिए, समझ नहीं आया। सिर्फ़ रकम लिख दीजिए, और साथ में \"महीना\" या "
                 "\"शिफ्ट\"।",
    },
    # The situation is the agency's own, kept in its settings.
    "recruit_ask_situation": {
        "hinglish": "{situation}", "english": "{situation}", "hindi": "{situation}",
    },
    "recruit_again_situation": {
        "hinglish": "Kripya thoda aur likhiye: us sthiti mein aap kya-kya karenge? Do-teen "
                    "vaakya kaafi hain.",
        "english": "Please write a little more: what would you do in that situation? Two or "
                   "three sentences are enough.",
        "hindi": "कृपया थोड़ा और लिखिए: उस स्थिति में आप क्या-क्या करेंगे? दो-तीन वाक्य काफ़ी हैं।",
    },
    "recruit_no_ids": {
        "hinglish": "Kripya yahan Aadhaar, PAN ya koi bhi ID number mat bhejiye. Documents "
                    "coordinator aapse milkar dekhenge.",
        "english": "Please do not send an Aadhaar, PAN or any other ID number here. The "
                   "coordinator will ask for documents in person.",
        "hindi": "कृपया यहाँ आधार, पैन या कोई भी आईडी नंबर मत भेजिए। दस्तावेज़ कोऑर्डिनेटर "
                 "आपसे मिलकर देखेंगे।",
    },
    "recruit_done": {
        "hinglish": "Dhanyavaad, sawaal poore ho gaye. Aapke jawab agency ke ek vyakti padhenge "
                    "aur aapko call karenge.",
        "english": "Thank you, those were all the questions. A person at the agency will read "
                   "your answers and call you.",
        "hindi": "धन्यवाद, सवाल पूरे हो गए। आपके जवाब एजेंसी के एक व्यक्ति पढ़ेंगे और "
                 "आपको कॉल करेंगे।",
    },
    "recruit_received": {
        "hinglish": "Aapka message mil gaya hai. Agency ke coordinator ise padhenge.",
        "english": "We have your message. The agency's coordinator will read it.",
        "hindi": "आपका संदेश मिल गया है। एजेंसी के कोऑर्डिनेटर इसे पढ़ेंगे।",
    },
    # --- the care coordinator (spec 010) ---------------------------------------
    # The three questions of a report are the agency's own and live in its
    # settings (`coordinator.DEMO_FACTS`). These are everything else it says.
    # None of them says anything about what happened or about anyone's health
    # (rule 60): a test holds each against the problem wording list.
    "care_thanks": {
        "hinglish": "Dhanyavaad, aapki report mil gayi.",
        "english": "Thank you, we have your report.",
        "hindi": "धन्यवाद, आपकी रिपोर्ट मिल गई।",
    },
    "care_raised": {
        "hinglish": "Batane ke liye dhanyavaad. Coordinator ise padhenge aur aapko call "
                    "karenge. Aur kuch ho to yahin likh dijiye.",
        "english": "Thank you for telling us. The coordinator will read this and call you. "
                   "If there is more, write it here.",
        "hindi": "बताने के लिए धन्यवाद। कोऑर्डिनेटर इसे पढ़ेंगे और आपको कॉल करेंगे। "
                 "और कुछ हो तो यहीं लिख दीजिए।",
    },
    "care_added": {
        "hinglish": "Yeh bhi coordinator ke liye jod diya gaya hai.",
        "english": "We have added this for the coordinator.",
        "hindi": "यह भी कोऑर्डिनेटर के लिए जोड़ दिया गया है।",
    },
    "care_family_line": {
        "hinglish": "{client} ki {when} ki visit ke baare mein coordinator aapko call karenge.",
        "english": "The coordinator will call you about {client}'s visit of {when}.",
        "hindi": "{client} की {when} की विज़िट के बारे में कोऑर्डिनेटर आपको कॉल करेंगे।",
    },
    "care_family_told": {
        "hinglish": "Batane ke liye dhanyavaad. Coordinator is baare mein aapko call karenge.",
        "english": "Thank you for telling us. The coordinator will call you about this.",
        "hindi": "बताने के लिए धन्यवाद। कोऑर्डिनेटर इस बारे में आपको कॉल करेंगे।",
    },
    "care_who_booked": {
        "hinglish": "{when} se shuru hone wali visit ke liye {caregiver} booked hain.",
        "english": "{caregiver} is booked for the visit starting {when}.",
        "hindi": "{when} से शुरू होने वाली विज़िट के लिए {caregiver} बुक हैं।",
    },
    "care_who_now": {
        "hinglish": "{caregiver} abhi {client} ke saath hain, check-in {time} par hua tha.",
        "english": "{caregiver} is with {client} now, and checked in at {time}.",
        "hindi": "{caregiver} अभी {client} के साथ हैं, चेक-इन {time} पर हुआ था।",
    },
    "care_who_arranging": {
        "hinglish": "{when} se shuru hone wali visit ke liye caregiver ka intezaam ho raha "
                    "hai. Kaun aayega, yeh coordinator aapko batayenge.",
        "english": "We are arranging a caregiver for the visit starting {when}. The "
                   "coordinator will tell you who is coming.",
        "hindi": "{when} से शुरू होने वाली विज़िट के लिए केयरगिवर का इंतज़ाम हो रहा है। "
                 "कौन आएगा, यह कोऑर्डिनेटर आपको बताएँगे।",
    },
    "care_arrived": {
        "hinglish": "{caregiver} ka check-in {time} par hua.",
        "english": "{caregiver} checked in at {time}.",
        "hindi": "{caregiver} का चेक-इन {time} पर हुआ।",
    },
    "care_not_arrived": {
        "hinglish": "{caregiver} ka check-in abhi tak hua nahi hai.",
        "english": "{caregiver} has not checked in yet.",
        "hindi": "{caregiver} का चेक-इन अभी तक हुआ नहीं है।",
    },
    # The note after a visit (spec 011, section 3.2): who came and when, from
    # the shift's own row, and with "told us" only after three plain answers.
    # Four sentences, by whether a leaving time is on the row and whether
    # "told us" is in it. Nothing else about a visit is ever said (rule 60).
    "care_note": {
        "hinglish": "{when} ki visit mein {caregiver} {client} ke saath rahe: check-in "
                    "{arrived} par hua, check-out {left} par.",
        "english": "{caregiver} was with {client} for the visit of {when}: checked in at "
                   "{arrived}, left at {left}.",
        "hindi": "{when} की विज़िट में {caregiver} {client} के साथ रहे: चेक-इन {arrived} पर "
                 "हुआ, चेक-आउट {left} पर।",
    },
    "care_note_usual": {
        "hinglish": "{when} ki visit mein {caregiver} {client} ke saath rahe: check-in "
                    "{arrived} par hua, check-out {left} par. Unhone bataya ki visit roz "
                    "jaisi rahi aur bataye gaye sab kaam ho gaye.",
        "english": "{caregiver} was with {client} for the visit of {when}: checked in at "
                   "{arrived}, left at {left}, and told us the visit went as usual and "
                   "everything asked for was done.",
        "hindi": "{when} की विज़िट में {caregiver} {client} के साथ रहे: चेक-इन {arrived} पर "
                 "हुआ, चेक-आउट {left} पर। उन्होंने बताया कि विज़िट रोज़ जैसी रही और बताए गए "
                 "सब काम हो गए।",
    },
    # The visit was completed by its end time: nobody gave a leaving time, so
    # none is said.
    "care_note_booked": {
        "hinglish": "{when} ki visit mein {caregiver} {client} ke saath rahe: check-in "
                    "{arrived} par hua. Visit {end} tak booked thi.",
        "english": "{caregiver} was with {client} for the visit of {when}: checked in at "
                   "{arrived}. The visit was booked until {end}.",
        "hindi": "{when} की विज़िट में {caregiver} {client} के साथ रहे: चेक-इन {arrived} पर "
                 "हुआ। विज़िट {end} तक बुक थी।",
    },
    "care_note_booked_usual": {
        "hinglish": "{when} ki visit mein {caregiver} {client} ke saath rahe: check-in "
                    "{arrived} par hua. Visit {end} tak booked thi. Unhone bataya ki visit "
                    "roz jaisi rahi aur bataye gaye sab kaam ho gaye.",
        "english": "{caregiver} was with {client} for the visit of {when}: checked in at "
                   "{arrived}, and told us the visit went as usual and everything asked "
                   "for was done. The visit was booked until {end}.",
        "hindi": "{when} की विज़िट में {caregiver} {client} के साथ रहे: चेक-इन {arrived} पर "
                 "हुआ। विज़िट {end} तक बुक थी। उन्होंने बताया कि विज़िट रोज़ जैसी रही और बताए "
                 "गए सब काम हो गए।",
    },
    # What a family is told when it answers the weekly question (section 3.4).
    "care_weekly_noted": {
        "hinglish": "Dhanyavaad, humne note kar liya hai.",
        "english": "Thank you, we have noted that.",
        "hindi": "धन्यवाद, हमने नोट कर लिया है।",
    },
    "care_weekly_words": {
        "hinglish": "Batane ke liye dhanyavaad. Coordinator ise padhenge.",
        "english": "Thank you for telling us. The coordinator will read this.",
        "hindi": "बताने के लिए धन्यवाद। कोऑर्डिनेटर इसे पढ़ेंगे।",
    },
    "care_family_other": {
        "hinglish": "Aapka message mil gaya hai. Coordinator aapse jald baat karenge. Yahan "
                    "aap pooch sakte hain ki kaun aa raha hai, aur caregiver aa gaye ya nahi.",
        "english": "We have your message. The coordinator will get back to you soon. Here "
                   "you can ask who is coming, and whether the caregiver has arrived.",
        "hindi": "आपका संदेश मिल गया है। कोऑर्डिनेटर आपसे जल्द बात करेंगे। यहाँ आप पूछ "
                 "सकते हैं कि कौन आ रहा है, और केयरगिवर आ गए या नहीं।",
    },
}


def render(key: str, language: str, **values: str) -> str:
    versions = TEMPLATES[key]
    return versions.get(language, versions["hinglish"]).format(**values)
