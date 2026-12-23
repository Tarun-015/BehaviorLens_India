"""Aspect seed lexicon (v1): English, Roman Hinglish and Devanagari patterns for 9 aspects.

These are *seeds*: they give weak aspect labels and train a classifier that must find the
aspect from the surrounding words (the seed words are masked during training). Precision and
recall of both are measured on the human labels in labelling/labels_v1.csv, not assumed.
An aspect tag says the text talks about that topic; whether it is praise or complaint comes
from the sentiment model.
"""
from __future__ import annotations

import re

ASPECTS = ("refund", "delivery_time", "order_accuracy", "payment", "customer_support",
           "price_fees", "app_tech", "account_kyc", "service_quality")

# Latin-script patterns are matched case-insensitively on word boundaries.
_LATIN = {
    "refund": r"refund\w*|money back|paisa wapa?s|paise wapa?s|paisa vapa?s|paise vapa?s|"
              r"return (?:request|pickup|policy|window)|returns? (?:not|rejected|denied)|replacement|"
              r"exchange (?:request|not)|reversal|reversed|chargeback|wapas nahi",
    "delivery_time": r"late|delay\w*|on time|time pe|der se|der ho|jaldi|eta|"
                     r"(?:not|never|still not|yet to be) (?:delivered|arrived|received|reached)|"
                     r"(?:fast|quick|instant|slow) delivery|delivered (?:in|within|on time|late|early)|"
                     r"\d+ ?(?:min|mins|minutes|hours|hrs|days) (?:late|delay)|no slots?|slots? (?:not|full)|"
                     r"waiting (?:for|time)|wait time|(?:no|not getting|cannot find|can't find) (?:drivers?|riders?|cabs?|captains?|autos?)|"
                     r"(?:driver|rider|captain) (?:not coming|cancell?ed|didn't come|did not come)",
    "order_accuracy": r"missing (?:item|items|product|products)|items? (?:missing|were missing)|"
                      r"wrong (?:item|items|product|order|size|colou?r|address)|damaged|"
                      r"broken (?:item|product|seal)|expired|rotten|stale|spoil(?:ed|t)|"
                      r"(?:fake|duplicate|used|old) product|not as (?:shown|described|expected)|"
                      r"different (?:item|product)|galat (?:item|saman|samaan|product|order)|"
                      r"kharab (?:saman|samaan|product|item)|tuta hua|toota",
    "payment": r"payments?|transactions?|txn|money (?:deducted|debited|cut|stuck|lost)|"
               r"amount (?:deducted|debited|stuck)|(?:deducted|debited) (?:but|and|twice)|upi|"
               r"autopay|auto[- ]?debit|cashback|wallet|card (?:declined|blocked)|"
               r"paisa kat|paise kat|paisa kata|paise kate|emi|bnpl|pay ?later",
    "customer_support": r"customer (?:care|support|service|executive)|support (?:team|staff)|"
                        r"help ?desk|help ?line|chat ?bot|bot replies|(?:no|zero|poor|worst|pathetic|bad|good|great) (?:response|support)|"
                        r"(?:agent|executive)s?|complaints?|tickets?|escalat\w*|raised (?:a )?(?:complaint|ticket|issue)",
    "price_fees": r"prices?|priced|pricey|pricy|expensive|costly|cheap\w*|overpriced|"
                  r"(?:platform|handling|delivery|convenience|surge|small cart|packaging|cancellation|rain|late night) "
                  r"(?:fee|fees|charge|charges)|surge|fares?|discounts?|coupons?|offers?|"
                  r"value for money|mehe?nga|mahanga|sasta|kiraya|hidden charges?|free delivery|"
                  r"memberships?|subscriptions?",
    "app_tech": r"crash\w*|bugs?|buggy|glitch\w*|hangs?|hanging|lag|laggy|lagging|"
                r"(?:not|doesn'?t|won'?t|isn'?t) (?:open|opening|load|loading|working)|not working|"
                r"server (?:down|error|issue)|error|otp|log ?in|sign ?in|logout|log out|"
                r"update|ui|interface|user friendly|easy to use|ads|notifications?|"
                r"slow app|app (?:is )?slow|chal nahi|khul nahi|nahi khul",
    "account_kyc": r"kyc|re-?kyc|video kyc|account (?:blocked|block|suspended|frozen|freeze|deactivated|banned|locked|on hold)|"
                   r"verification|verify|pan card|aadh?aa?r|blocked my account|account band",
    "service_quality": r"quality|taste[ds]?|tasty|swaad|cold food|food (?:was )?(?:cold|bad|good|great|awful)|"
                       r"fresh\w*|hygien\w*|dirty|ganda|clean|saaf|rude|behaviou?r|misbehav\w*|badtameez\w*|"
                       r"rash driving|polite|(?:teachers?|faculty|lectures?|classes|course|content|notes|batch) "
                       r"(?:is|are|was|were)?\s?(?:good|bad|great|best|worst|poor|amazing|helpful|useless)|"
                       r"size (?:issue|problem)|fitting",
}
# Devanagari terms are matched as plain substrings (word boundaries are unreliable there).
_DEVANAGARI = {
    "refund": "रिफंड|रिफ़ंड|पैसा वापस|पैसे वापस|रिटर्न",
    "delivery_time": "देर|लेट|समय पर|जल्दी",
    "order_accuracy": "गलत सामान|सामान गलत|खराब सामान|टूटा|एक्सपायर",
    "payment": "पेमेंट|भुगतान|पैसे कट|पैसा कट|ट्रांजेक्शन|ट्रांजैक्शन|यूपीआई|कैशबैक",
    "customer_support": "कस्टमर केयर|ग्राहक सेवा|शिकायत|सपोर्ट|हेल्पलाइन",
    "price_fees": "महंगा|महँगा|सस्ता|चार्ज|किराया|दाम|कीमत|ऑफर|डिस्काउंट",
    "app_tech": "ओटीपी|लॉगिन|नहीं खुल|अपडेट|हिंदी में|बग",
    "account_kyc": "केवाईसी|अकाउंट बंद|खाता बंद|आधार|ब्लॉक|वेरिफिकेशन",
    "service_quality": "बदतमीज|गंदा|साफ|क्वालिटी|गुणवत्ता|स्वाद|शिक्षक|टीचर|व्यवहार",
}

PATTERNS = {a: re.compile(rf"(?i)\b(?:{_LATIN[a]})\b|{_DEVANAGARI[a]}") for a in ASPECTS}
ANY_ASPECT = re.compile("|".join(f"(?:{p.pattern.replace('(?i)', '')})" for p in PATTERNS.values()), re.I)


def keyword_aspects(text: str | None) -> dict[str, bool]:
    t = text or ""
    return {a: bool(PATTERNS[a].search(t)) for a in ASPECTS}


def mask_seeds(text: str | None) -> str:
    """Remove every seed match, so a classifier has to learn from the remaining words."""
    return ANY_ASPECT.sub(" ", text or "")
