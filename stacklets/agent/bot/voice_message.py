"""What a Matrix voice message carries besides its file.

When Stacky answers in voice, the bot uploads the speech as an Ogg Opus
file and sends it as a Matrix `m.audio` event. This module gives the
fields that make the phone apps show that event as a voice message:

    content = voice_message_fields(audio)   # merged into the m.audio event
    # {"org.matrix.msc3245.voice": {},
    #  "org.matrix.msc1767.audio": {"duration": 2480}}

A voice message is an `m.audio` event with two unstable blocks (MSC3245 v1,
the shape Element sends). `org.matrix.msc3245.voice` marks it as a voice
message. `org.matrix.msc1767.audio` holds its length in milliseconds and an
optional waveform.

Why the length is necessary: Element X reads events with ruma, and ruma
requires `duration` in the audio block. An event with an empty block does
not parse, and the app shows "Unsupported event" in its place. Element Web
plays the same event (Stacky's voice answers on the phone).

The length comes from the Ogg Opus file itself, as the speech server sends
it. Because of this, no decoder is necessary.

Worked example: Homer asks "What's on the shopping list?" in voice.
The speech server returns 2.48 s of Opus. Its last Ogg page has the
granule position 119,352 and the Opus header names a pre-skip of 312
samples. The event carries `"duration": 2480`, because (119,352 - 312) /
48,000 s is 2,480 ms.
"""

from __future__ import annotations

__all__ = ["opus_milliseconds", "voice_message_fields"]

# Opus counts its granule positions at 48 kHz, whatever the input rate (RFC 7845 §4).
_OPUS_RATE = 48_000
_PAGE = b"OggS"
_PAGE_HEADER = 27


def voice_message_fields(audio: bytes) -> dict:
    """The fields that make an `m.audio` event a voice message clients can read.

    The audio block goes only with its length: without one it is left out,
    and the event stays a voice message every client parses. `info` stays
    the sender's, because the bot framework merges these fields over the
    event's top level. An `info` here would replace its mimetype and size.

    >>> voice_message_fields(b"not opus")
    {'org.matrix.msc3245.voice': {}}
    >>> voice_message_fields(_example_opus(granule=119_352, pre_skip=312))
    {'org.matrix.msc3245.voice': {}, 'org.matrix.msc1767.audio': {'duration': 2480}}
    """
    fields: dict = {"org.matrix.msc3245.voice": {}}
    milliseconds = opus_milliseconds(audio)
    if milliseconds is not None:
        fields["org.matrix.msc1767.audio"] = {"duration": milliseconds}
    return fields


def opus_milliseconds(audio: bytes) -> int | None:
    """The length of an Ogg Opus stream in milliseconds, or None when `audio` is none.

    The last page's granule position counts the samples played, plus the
    pre-skip the Opus header names (RFC 7845 §4.2): the decoder drops those.
    The pages are walked from the start, because "OggS" may also occur
    inside the audio.

    >>> opus_milliseconds(_example_opus(granule=48_312, pre_skip=312))
    1000
    >>> opus_milliseconds(b"RIFF....WAVE") is None
    True
    """
    position, granule, pre_skip = 0, -1, None
    while audio.startswith(_PAGE, position) and position + _PAGE_HEADER <= len(audio):
        segments = audio[position + 26]
        body = position + _PAGE_HEADER + segments
        if body > len(audio):
            break
        if audio.startswith(b"OpusHead", body):
            pre_skip = int.from_bytes(audio[body + 10:body + 12], "little")
        # -1: the page has no position of its own, because no packet ends on it.
        page_granule = int.from_bytes(audio[position + 6:position + 14], "little", signed=True)
        if page_granule >= 0:
            granule = page_granule
        position = body + sum(audio[position + _PAGE_HEADER:body])
    if pre_skip is None or granule < 0:
        return None
    return max(0, granule - pre_skip) * 1000 // _OPUS_RATE


# ── Examples ──


def _example_opus(*, granule: int, pre_skip: int) -> bytes:
    """A minimal Ogg Opus stream for the examples: a header page, then one
    page whose granule position is `granule`."""
    head = b"OpusHead" + bytes([1, 1]) + pre_skip.to_bytes(2, "little") + bytes(7)
    return _example_page(0, head) + _example_page(granule, b"\x00")


def _example_page(granule: int, body: bytes) -> bytes:
    """One Ogg page with a single segment holding `body`."""
    header = _PAGE + bytes(2) + granule.to_bytes(8, "little", signed=True) + bytes(12)
    return header + bytes([1, len(body)]) + body
