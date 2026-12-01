"""The AI box: a teal box with an AI-written text, a label and a stamp saying when and by whom.

    from memory_ui import aibox

    html = aibox.box(text="November was ...", label="✦ The month in short",
                     stamp="written by famstack's AI on 29 November")
    html = aibox.box(text="...", label="...", stamp="+2 newer entries", tip="Written 26 November · updates soon")

The box knows no page: the caller gives the words, already in the
household's language and for the AI's route (`memory_ui.ai_route`). The
diary's month is the first caller, a topic page can be the next.

With a `tip`, the stamp is the older text's: a dotted underline, and one
line that opens above it on hover, on focus and on a tap (a phone has no
hover). The pages' `aibox.css` opens it on hover and focus; `aibox.js` toggles it on a tap.
The line sits above the stamp, so it covers none of the box's text.

`box` returns "" for an empty text, so a page draws no frame around nothing.
Pure: no I/O. Every word is escaped.
"""

from __future__ import annotations

from html import escape

__all__ = ["box"]

def box(*, text: str, label: str, stamp: str, tip: str = "", ident: str = "aibox") -> str:
    """The box for `text` ("" when there is none), headed by `label` and stamped `stamp`;
    a non-empty `tip` makes the stamp the older text's, with `tip` above it. `ident` names the
    box on its page, so its label names its section; a page with two boxes gives each its own."""
    if not text.strip():
        return ""
    mark = (f'<span class="view-newer" tabindex="0" role="button" aria-describedby="{ident}-tip">{escape(stamp)}'
            f'<span class="tip" role="tooltip" id="{ident}-tip">{escape(tip)}</span></span>'
            if tip else f'<span class="view-stamp">{escape(stamp)}</span>')
    return (f'<section class="view" aria-labelledby="{ident}">'
            f'<div class="view-top"><p class="view-label" id="{ident}">{escape(label)}</p>{mark}</div>'
            f'<p class="sum">{escape(text)}</p></section>')
