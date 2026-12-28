"""Docs OCR configuration rendered for Paperless."""

import shutil
from pathlib import Path

from stacklets.docs.env import render


REPO = Path(__file__).resolve().parents[3]


def test_unset_ocr_languages_preserve_the_existing_default():
    env = render({}, {})

    assert env["PAPERLESS_OCR_LANGUAGE"] == "deu+eng"
    assert env["PAPERLESS_OCR_LANGUAGES"] == ""


def test_configured_languages_select_ocr_and_install_extra_packs():
    config = {
        "docs": {
            "ocr_languages": ["deu", "eng", "nld", "srp", "srp_latn", "urd"],
        },
    }

    env = render(config, {})

    assert env["PAPERLESS_OCR_LANGUAGE"] == "deu+eng+nld+srp+srp_latn+urd"
    assert env["PAPERLESS_OCR_LANGUAGES"] == "nld srp srp-latn urd"


def test_language_codes_can_have_multiple_suffix_components():
    env = render({"docs": {"ocr_languages": ["eng", "chi_sim_vert"]}}, {})

    assert env["PAPERLESS_OCR_LANGUAGE"] == "eng+chi_sim_vert"
    assert env["PAPERLESS_OCR_LANGUAGES"] == "chi-sim-vert"


def test_invalid_ocr_language_code_is_rejected():
    config = {"docs": {"ocr_languages": ["eng", "not a code"]}}

    try:
        render(config, {})
    except ValueError as exc:
        assert "not a code" in str(exc)
    else:
        raise AssertionError("invalid OCR language was accepted")


def test_stack_env_uses_the_docs_owned_renderer(tmp_path):
    from stack import Stack, render as render_module

    (tmp_path / "stacklets").mkdir()
    shutil.copytree(REPO / "stacklets" / "docs", tmp_path / "stacklets" / "docs")
    (tmp_path / ".stack").mkdir()
    (tmp_path / ".stack" / "secrets.toml").write_text("")
    (tmp_path / "users.toml").write_text("")
    (tmp_path / "stack.toml").write_text(f"""
[core]
data_dir = "{tmp_path / 'data'}"
timezone = "UTC"
language = "en"

[docs]
ocr_languages = ["eng", "nld", "urd"]
""")

    env = render_module.env(Stack(root=tmp_path, data=tmp_path / "data"), "docs")

    assert env["PAPERLESS_OCR_LANGUAGE"] == "eng+nld+urd"
    assert env["PAPERLESS_OCR_LANGUAGES"] == "nld urd"


def _docs_stack(tmp_path, languages):
    from stack import Stack

    (tmp_path / "stacklets").mkdir()
    shutil.copytree(REPO / "stacklets" / "docs", tmp_path / "stacklets" / "docs")
    (tmp_path / ".stack").mkdir()
    (tmp_path / ".stack" / "secrets.toml").write_text("")
    (tmp_path / "users.toml").write_text("")
    (tmp_path / "stack.toml").write_text(f"""
[core]
data_dir = "{tmp_path / 'data'}"
timezone = "UTC"
language = "en"

[docs]
ocr_languages = {languages}
""")
    return Stack(root=tmp_path, data=tmp_path / "data")


def test_a_code_that_is_not_a_tesseract_language_is_refused_by_name():
    for code in ("xyz", "not a code"):
        try:
            render({"docs": {"ocr_languages": ["eng", code]}}, {})
        except ValueError as exc:
            message = str(exc)
            assert "[docs].ocr_languages" in message
            assert repr(code) in message
        else:
            raise AssertionError(f"{code!r} was accepted")


def test_stack_up_docs_reports_an_unknown_language_as_an_error(tmp_path):
    stck = _docs_stack(tmp_path, '["eng", "xyz"]')

    result = stck.up("docs")

    assert "[docs].ocr_languages" in result["error"]
    assert "'xyz'" in result["error"]
