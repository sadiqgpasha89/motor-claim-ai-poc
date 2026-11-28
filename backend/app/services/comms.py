"""Customer communication agent: plain-language, multilingual (en/hi), deterministic templates.

Messages never disclose fraud analysis and never promise an outcome that a human has not decided. Handler free text
(decline rationale, internal notes) is never interpolated into a customer message: only the document-chase prompt, which
a handler writes for the customer, carries free text."""

from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import Claim, Message

TEMPLATES: dict[str, dict[str, str]] = {
    "claim_registered": {
        "en": "Your claim {n} is registered. We will review your documents and keep you updated here.",
        "hi": "आपका क्लेम {n} दर्ज हो गया है। हम आपके दस्तावेज़ों की जाँच करेंगे और यहीं अपडेट देते रहेंगे।",
    },
    "documents_required": {
        "en": "Claim {n}: we need a few more documents to continue — {detail}. Your claim clock is paused until we receive them.",
        "hi": "क्लेम {n}: आगे बढ़ने के लिए कुछ और दस्तावेज़ चाहिए — {detail}। दस्तावेज़ मिलने तक समय-सीमा रुकी रहेगी।",
    },
    "survey_assigned": {
        "en": "Claim {n}: a surveyor will contact you within 24 hours to inspect the vehicle.",
        "hi": "क्लेम {n}: सर्वेयर 24 घंटे के भीतर वाहन के निरीक्षण के लिए आपसे संपर्क करेंगे।",
    },
    "additional_verification": {
        "en": "Claim {n}: your claim needs additional verification by a senior claims officer. We will update you as soon as it is complete.",
        "hi": "क्लेम {n}: आपके क्लेम की वरिष्ठ अधिकारी द्वारा अतिरिक्त जाँच आवश्यक है। पूरा होते ही हम आपको सूचित करेंगे।",
    },
    "settlement_approved": {
        "en": "Good news — claim {n} is approved for INR {detail}. Payment will be released shortly.",
        "hi": "खुशखबरी — क्लेम {n} INR {detail} के लिए स्वीकृत हो गया है। भुगतान जल्द जारी किया जाएगा।",
    },
    "payment_initiated": {
        "en": "Claim {n}: payment of INR {detail} has been initiated.",
        "hi": "क्लेम {n}: INR {detail} का भुगतान शुरू कर दिया गया है।",
    },
    "claim_closed": {
        "en": "Claim {n} is settled and closed. Thank you for your patience.",
        "hi": "क्लेम {n} का निपटान हो गया है और इसे बंद कर दिया गया है। आपके धैर्य के लिए धन्यवाद।",
    },
    "claim_declined": {
        "en": "Claim {n}: after review by a claims officer, we are unable to settle this claim. The written reasons will be shared with you by the claims team. You may escalate to our grievance team.",
        "hi": "क्लेम {n}: क्लेम अधिकारी की समीक्षा के बाद हम इस क्लेम का निपटान नहीं कर सकते। लिखित कारण क्लेम टीम द्वारा आपके साथ साझा किए जाएंगे। आप हमारी शिकायत टीम से संपर्क कर सकते हैं।",
    },
}


def notify(db: Session, claim: Claim, event: str, detail: str = "") -> Message:
    lang = claim.preferred_language if claim.preferred_language in {"en", "hi"} else "en"
    body = TEMPLATES[event][lang].format(n=claim.claim_number, detail=detail)
    msg = Message(claim_id=claim.id, event=event, channel="whatsapp" if lang == "hi" else "sms", language=lang, body=body)
    db.add(msg)
    return msg
