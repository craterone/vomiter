"""格式检测与转码判断单元测试。"""

from pathlib import Path

import pytest

from vomiter.converter import ConversionError, MediaProbeInfo, needs_conversion


def test_needs_conversion_direct_audio() -> None:
    info = MediaProbeInfo(
        has_audio=True,
        has_video=False,
        audio_codec="pcm_s16le",
        format_name="wav",
    )
    assert needs_conversion(Path("sample.wav"), info) is False


def test_needs_conversion_video_container() -> None:
    info = MediaProbeInfo(
        has_audio=True,
        has_video=True,
        audio_codec="aac",
        format_name="mov,mp4,m4a,3gp,3g2,mj2",
    )
    assert needs_conversion(Path("sample.mp4"), info) is True


def test_needs_conversion_unknown_codec() -> None:
    info = MediaProbeInfo(
        has_audio=True,
        has_video=False,
        audio_codec="wmav2",
        format_name="asf",
    )
    assert needs_conversion(Path("sample.wma"), info) is True


def test_needs_conversion_force() -> None:
    info = MediaProbeInfo(
        has_audio=True,
        has_video=False,
        audio_codec="mp3",
        format_name="mp3",
    )
    assert needs_conversion(Path("sample.mp3"), info, force_convert=True) is True


def test_needs_conversion_no_audio_raises() -> None:
    info = MediaProbeInfo(
        has_audio=False,
        has_video=True,
        audio_codec=None,
        format_name="mp4",
    )
    with pytest.raises(ConversionError):
        needs_conversion(Path("silent.mp4"), info)
