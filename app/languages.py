import re
from collections import Counter

LANGUAGES = {
    "en": "inglês",
    "ru": "russo",
    "de": "alemão",
    "fr": "francês",
    "es": "espanhol",
    "it": "italiano",
    "nl": "holandês",
    "uk": "ucraniano",
    "pl": "polonês",
    "sv": "sueco",
    "ja": "japonês",
    "zh": "chinês",
}

# Palavras frequentes que distinguem os idiomas de alfabeto latino
_COMMON = {
    "en": "the and of to is was that he she with it you for",
    "de": "der die und das ist nicht ich sie mit auf ein zu war",
    "fr": "le la les et des est une que il dans pas pour qui",
    "es": "el la los y que es una en por con para del se",
    "it": "il la che e di non una per sono della gli con ho",
    "nl": "de het een en van is niet dat zijn ik op met voor",
    "sv": "och att det som en är inte jag med för på var han",
    "pl": "i w nie się na że to jest z do jak co jego",
}


def language_name(code: str) -> str:
    return LANGUAGES.get(code, code)


def detect(text: str) -> str:
    """Identifica o idioma pelo alfabeto ou pelas palavras mais comuns."""
    sample = text[:20_000]
    if re.search(r"[\u3040-\u30ff]", sample):
        return "ja"
    if len(re.findall(r"[\u4e00-\u9fff]", sample)) > 50:
        return "zh"
    if len(re.findall(r"[\u0400-\u04ff]", sample)) > 100:
        return "uk" if re.search(r"[іїєґ]", sample, re.IGNORECASE) else "ru"
    words = Counter(re.findall(r"[^\W\d_]+", sample.lower()))
    return max(_COMMON, key=lambda code: sum(words[word] for word in _COMMON[code].split()))
