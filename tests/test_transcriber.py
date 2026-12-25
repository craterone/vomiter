"""Whisper 字幕输出结构与 1.json 对齐单元测试。"""

from dataclasses import dataclass

from vomiter.transcriber import build_subtitle_segments, seconds_to_ms, split_word_to_tokens


@dataclass
class _FakeWord:
    start: float
    end: float
    word: str


@dataclass
class _FakeSegment:
    start: float
    end: float
    text: str
    words: list[_FakeWord]


def test_seconds_to_ms() -> None:
    assert seconds_to_ms(0.0) == 0
    assert seconds_to_ms(0.7) == 700
    assert seconds_to_ms(1.9914) == 1991


def test_split_word_to_tokens_with_punctuation() -> None:
    tokens = split_word_to_tokens(" key.", 238, 700)
    assert [t.model_dump() for t in tokens] == [
        {"end": 700, "start": 238, "text": " key"},
        {"end": 700, "start": 700, "text": "."},
    ]


def test_build_subtitle_segments_matches_schema() -> None:
    raw_segments = [
        _FakeSegment(
            start=0.0,
            end=0.7,
            text=" This is a key.",
            words=[
                _FakeWord(start=0.005, end=0.114, word=" This"),
                _FakeWord(start=0.114, end=0.142, word=" is"),
                _FakeWord(start=0.171, end=0.200, word=" a"),
                _FakeWord(start=0.238, end=0.700, word=" key."),
            ],
        )
    ]

    segments = build_subtitle_segments(raw_segments)
    assert len(segments) == 1
    dumped = segments[0].model_dump()
    assert dumped == {
        "end": 700,
        "sequence": 0,
        "start": 0,
        "text": " This is a key.",
        "tokens": [
            {"end": 114, "start": 5, "text": " This"},
            {"end": 142, "start": 114, "text": " is"},
            {"end": 200, "start": 171, "text": " a"},
            {"end": 700, "start": 238, "text": " key"},
            {"end": 700, "start": 700, "text": "."},
        ],
        "type": "Speech",
    }


def test_build_subtitle_segments_reports_progress() -> None:
    raw_segments = [
        _FakeSegment(start=0.0, end=2.5, text="First", words=[]),
        _FakeSegment(start=2.5, end=10.0, text="Second", words=[]),
    ]
    reported: list[tuple[float, dict | None]] = []

    build_subtitle_segments(
        raw_segments,
        duration=10.0,
        on_progress=lambda pct, detail: reported.append((pct, detail)),
    )

    assert len(reported) == 2
    assert reported[0][0] == 25.0
    assert reported[0][1] == {
        "segment_count": 1,
        "audio_position": 2.5,
        "audio_duration": 10.0,
    }
    assert reported[1][0] == 100.0
