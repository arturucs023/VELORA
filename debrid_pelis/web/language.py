"""Clasificación estricta de idioma para las fuentes de vídeo.

La app solo ofrece audio en castellano [ESP] o inglés [ENG]. Cualquier otra
lengua, incluido el español latino, se descarta antes de llegar a la interfaz.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


FLAG_RE = re.compile(r"[\U0001F1E6-\U0001F1FF]{2}")

SPANISH_FLAGS = {"\U0001F1EA\U0001F1F8"}  # 🇪🇸
ENGLISH_FLAGS = {
    "\U0001F1EC\U0001F1E7",  # 🇬🇧
    "\U0001F1FA\U0001F1F8",  # 🇺🇸
    "\U0001F1E6\U0001F1FA",  # 🇦🇺
    "\U0001F1F3\U0001F1FF",  # 🇳🇿
    "\U0001F1EE\U0001F1EA",  # 🇮🇪
}
LATINO_FLAGS = {
    "\U0001F1F2\U0001F1FD",  # 🇲🇽
    "\U0001F1E6\U0001F1F7",  # 🇦🇷
    "\U0001F1E8\U0001F1F1",  # 🇨🇱
    "\U0001F1E8\U0001F1F4",  # 🇨🇴
    "\U0001F1F5\U0001F1EA",  # 🇵🇪
    "\U0001F1FB\U0001F1EA",  # 🇻🇪
    "\U0001F1FA\U0001F1FE",  # 🇺🇾
    "\U0001F1EA\U0001F1E8",  # 🇪🇨
    "\U0001F1E8\U0001F1FA",  # 🇨🇺
    "\U0001F1E9\U0001F1F4",  # 🇩🇴
    "\U0001F1EC\U0001F1F9",  # 🇬🇹
    "\U0001F1ED\U0001F1F3",  # 🇭🇳
    "\U0001F1F8\U0001F1FB",  # 🇸🇻
    "\U0001F1F3\U0001F1EE",  # 🇳🇮
    "\U0001F1F5\U0001F1E6",  # 🇵🇦
    "\U0001F1F5\U0001F1F7",  # 🇵🇷
    "\U0001F1E7\U0001F1F4",  # 🇧🇴
    "\U0001F1F5\U0001F1FE",  # 🇵🇾
    "\U0001F1E8\U0001F1F7",  # 🇨🇷
}

CASTILIAN_RE = re.compile(
    r"(?i)(?<![a-z])(?:castellano|castilian|espa[nñ]a)(?![a-z])"
)
SPANISH_RE = re.compile(
    r"(?i)(?<![a-z])(?:espa[nñ]ol|spanish|esp|spa|es[-_]es)(?![a-z])"
)
LATINO_RE = re.compile(
    r"(?i)(?<![a-z])(?:latino|latina|latinoam[eé]rica|espa[nñ]ol\s+latino|lat|lat[-_]am)(?![a-z])"
)
ENGLISH_RE = re.compile(
    r"(?i)(?<![a-z])(?:english|ingl[eé]s|eng|en[-_](?:us|gb|uk|au)|original\s+english)(?![a-z])"
)
SUBTITLE_RE = re.compile(
    r"(?i)(?<![a-z])(?:subs?|subtitles?|subtitulad[oa]s?|subt[ií]tulos?|vose|v\.?o\.?s\.?e\.?)(?![a-z])"
)
OTHER_LANGUAGE_RE = re.compile(
    r"(?i)(?<![a-z])(?:alem[aá]n|german|deutsch|franc[eé]s|french|italiano|italian|"
    r"ruso|russian|polaco|polish|portugu[eé]s|portuguese|japon[eé]s|japanese|"
    r"coreano|korean|chino|chinese|hindi|tamil|telugu|turco|turkish|"
    r"[aá]rabe|arabic|neerland[eé]s|dutch|sueco|swedish|dan[eé]s|danish|"
    r"noruego|norwegian|finland[eé]s|finnish|checo|czech|h[uú]ngaro|hungarian|"
    r"ucraniano|ukrainian|rumano|romanian|griego|greek|hebreo|hebrew|"
    r"tailand[eé]s|thai|indonesio|indonesian|vietnamita|vietnamese)(?![a-z])"
)


def normalize_text(value: str) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return text.casefold()


@dataclass(frozen=True)
class LanguageInfo:
    code: str | None
    label: str

    @property
    def allowed(self) -> bool:
        return self.code in ("es", "en")


def detect_language(*values: object) -> LanguageInfo:
    """Devuelve ``es`` para castellano, ``en`` para inglés o ``None``.

    El castellano tiene prioridad sobre el inglés. El latino solo se acepta si
    la misma fuente declara también castellano.
    """

    text = normalize_text(" ".join(str(value or "") for value in values))
    flags = set(FLAG_RE.findall(text))

    # Cualquier bandera que no sea ESP/ENG significa que el archivo lleva
    # otro idioma (audio o subtítulos). Se descarta entero.
    allowed_flags = SPANISH_FLAGS | ENGLISH_FLAGS
    if flags - allowed_flags:
        return LanguageInfo(None, "")

    has_spanish_flag = bool(flags & SPANISH_FLAGS)
    has_english_flag = bool(flags & ENGLISH_FLAGS)
    has_latino_flag = bool(flags & LATINO_FLAGS)

    has_castilian_word = bool(CASTILIAN_RE.search(text))
    has_spanish_word = bool(SPANISH_RE.search(text))
    has_latino_word = bool(LATINO_RE.search(text))
    has_english_word = bool(ENGLISH_RE.search(text))
    has_subtitle_marker = bool(SUBTITLE_RE.search(text))
    has_other_language = bool(OTHER_LANGUAGE_RE.search(text)) and (
        "\U0001F50A" in text or "audio" in text
    )

    # Cualquier mención explícita a otro idioma invalida la fuente, aunque
    # también tenga audio en español o inglés.
    if has_other_language:
        return LanguageInfo(None, "")

    # Un archivo con "Spanish subs" o "VOSE" no es audio castellano. Si
    # además declara inglés, se etiqueta ENG; si no, se descarta.
    if has_subtitle_marker and not has_castilian_word:
        if has_english_flag or has_english_word:
            return LanguageInfo("en", "ENG")
        return LanguageInfo(None, "")

    # El latino manda sobre "Spanish"/"Español" genéricos. Solo se acepta si
    # la misma fuente declara castellano de forma explícita (palabra o 🇪🇸).
    if (has_latino_flag or has_latino_word) and not (
        has_spanish_flag or has_castilian_word
    ):
        if has_english_flag or has_english_word:
            return LanguageInfo("en", "ENG")
        return LanguageInfo(None, "")

    if has_spanish_flag or has_castilian_word or has_spanish_word:
        return LanguageInfo("es", "ESP")
    if has_english_flag or has_english_word:
        return LanguageInfo("en", "ENG")
    return LanguageInfo(None, "")


def language_label(code: str | None) -> str:
    return {"es": "ESP", "en": "ENG"}.get(str(code or "").lower(), "")
