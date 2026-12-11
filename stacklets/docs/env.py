"""Render docs configuration into Paperless environment variables."""

from __future__ import annotations

import re


DEFAULT_OCR_LANGUAGES = ["deu", "eng"]
PAPERLESS_BUNDLED_LANGUAGES = {"deu", "eng", "fra", "ita", "spa"}
LANGUAGE_CODE = re.compile(r"^[a-z]{3}(?:_[a-z0-9]+)*$")

# The traineddata names of Tesseract's language data
# (https://tesseract-ocr.github.io/tessdoc/Data-Files-in-different-versions.html).
# Paperless installs a missing language as a package at container start, so a
# code outside this list would only fail there.
TESSERACT_LANGUAGES = frozenset("""
afr amh ara asm aze aze_cyrl bel ben bod bos bre bul cat ceb ces chi_sim
chi_sim_vert chi_tra chi_tra_vert chr cos cym dan dan_frak deu deu_frak deu_latf
div dzo ell eng enm epo equ est eus fao fas fil fin fra frk frm fry gla gle glg
grc guj hat heb hin hrv hun hye iku ind isl ita ita_old jav jpn jpn_vert kan kat
kat_old kaz khm kir kmr kor kor_vert lao lat lav lit ltz mal mar mkd mlt mon mri
msa mya nep nld nor oci ori osd pan pol por pus que ron rus san sin slk slk_frak
slv snd spa spa_old sqi srp srp_latn sun swa swe syr tam tat tel tgk tha tir ton
tur uig ukr urd uzb uzb_cyrl vie yid yor
""".split())


def render(config: dict, env: dict) -> dict:
    languages = config.get("docs", {}).get(
        "ocr_languages", DEFAULT_OCR_LANGUAGES
    )
    if not isinstance(languages, list) or not languages:
        raise ValueError("[docs].ocr_languages must be a non-empty TOML list")

    invalid = [
        language
        for language in languages
        if not isinstance(language, str) or not LANGUAGE_CODE.fullmatch(language)
    ]
    if invalid:
        raise ValueError(
            "Invalid [docs].ocr_languages code(s): "
            + ", ".join(repr(language) for language in invalid)
        )

    unknown = [language for language in languages if language not in TESSERACT_LANGUAGES]
    if unknown:
        raise ValueError(
            "Unknown [docs].ocr_languages code(s): "
            + ", ".join(repr(language) for language in unknown)
            + ". Use Tesseract language codes such as \"deu\" or \"eng\"."
        )

    rendered = dict(env)
    rendered["PAPERLESS_OCR_LANGUAGE"] = "+".join(languages)
    rendered["PAPERLESS_OCR_LANGUAGES"] = " ".join(
        language.replace("_", "-")
        for language in languages
        if language not in PAPERLESS_BUNDLED_LANGUAGES
    )
    return rendered
