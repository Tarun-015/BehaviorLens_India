"""Rule-based script/language tag: devanagari, roman_hinglish or english.

Same rule as the profiling step: any Devanagari character -> devanagari; else two or
more common Hindi function/opinion words in Latin script -> roman_hinglish; else english.
It is a heuristic (English text with "ho" or "se" twice can be tagged Hinglish), used for
slicing results, not as a language-ID model.
"""
from __future__ import annotations

import re

DEVANAGARI = re.compile(r"[\u0900-\u097F]")
HINGLISH_WORDS = re.compile(
    r"\b(hai|hain|nahi|nhi|nahin|nai|kya|bhi|mein|mai|mera|meri|mujhe|ko|se|ka|ki|ke|kar|"
    r"karo|kiya|diya|raha|rahi|tha|thi|bahut|bohot|accha|acha|achha|paisa|paise|bekar|"
    r"bakwas|yaar|kuch|sab|aur|lekin|wala|wali|hota|hoti|ho|gaya|gayi)\b"
)
LANGS = ("english", "roman_hinglish", "devanagari")


def tag_lang(text: str | None) -> str:
    if not text:
        return "english"
    if DEVANAGARI.search(text):
        return "devanagari"
    if len(HINGLISH_WORDS.findall(text.lower())) >= 2:
        return "roman_hinglish"
    return "english"
