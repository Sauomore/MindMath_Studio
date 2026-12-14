"""导入流水线前半段：编码探测、分隔符探测、转码。

这些断言覆盖方案 §7.5 的三个关键承诺：中文编码能识别、分隔符能识别、
转码可进度可取消。
"""

from __future__ import annotations

import codecs
from pathlib import Path

import pytest

from mindmath.data.importers import (
    DELIMITER_CANDIDATES,
    ImportCancelledError,
    detect_delimiter,
    detect_encoding,
    plan_import,
    transcode_to_utf8,
)


# ── 编码探测 ────────────────────────────────────────────────────
def test_detects_plain_utf8() -> None:
    assert detect_encoding("温度,压力\n20,1\n".encode()) == "utf-8"


def test_detects_utf8_with_bom() -> None:
    sample = codecs.BOM_UTF8 + "温度\n20\n".encode()
    assert detect_encoding(sample) == "utf-8-sig"


def test_detects_gb18030() -> None:
    """中文 CSV 在 Excel 里另存后通常是 GB18030，这是最常见的真实场景。"""
    sample = "温度,压力\n20.5,1.01\n".encode("gb18030")
    assert detect_encoding(sample) == "gb18030"


def test_detects_utf16_by_bom() -> None:
    sample = "a,b\n1,2\n".encode("utf-16")
    assert detect_encoding(sample) == "utf-16"


def test_ascii_is_valid_utf8() -> None:
    assert detect_encoding(b"a,b\n1,2\n") == "utf-8"


# ── 分隔符探测 ──────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a,b,c\n1,2,3\n", ","),
        ("a\tb\tc\n1\t2\t3\n", "\t"),
        ("a;b;c\n1;2;3\n", ";"),
        ("a|b|c\n1|2|3\n", "|"),
    ],
)
def test_detects_delimiters(text: str, expected: str) -> None:
    assert detect_delimiter(text) == expected


def test_quoted_commas_do_not_confuse_tab_file() -> None:
    text = 'name\tnote\n"x, y, z"\t1\n"a, b"\t2\n'
    assert detect_delimiter(text) == "\t"


def test_single_column_defaults_to_comma() -> None:
    assert detect_delimiter("value\n1\n2\n") == ","


def test_empty_sample_defaults_to_comma() -> None:
    assert detect_delimiter("") == ","


def test_all_candidates_declared() -> None:
    assert DELIMITER_CANDIDATES == (",", "\t", ";", "|")


def test_plan_combines_both(tmp_path: Path) -> None:
    sample = "温度;压力\n20,5;1,01\n".encode("gb18030")
    plan = plan_import(sample)
    assert plan.encoding == "gb18030"
    assert plan.delimiter == ";"


# ── 转码 ────────────────────────────────────────────────────────
def _write(path: Path, text: str, encoding: str) -> Path:
    path.write_bytes(text.encode(encoding))
    return path


def test_transcode_gb18030_to_utf8(tmp_path: Path) -> None:
    source = _write(tmp_path / "in.csv", "温度,压力\n20.5,1.01\n", "gb18030")
    target = tmp_path / "out.csv"
    transcode_to_utf8(source, target, "gb18030", total_bytes=source.stat().st_size)
    assert target.read_text(encoding="utf-8") == "温度,压力\n20.5,1.01\n"


def test_transcode_utf8_is_identity(tmp_path: Path) -> None:
    text = "a,b\n1,2\n"
    source = _write(tmp_path / "in.csv", text, "utf-8")
    target = tmp_path / "out.csv"
    transcode_to_utf8(source, target, "utf-8", total_bytes=source.stat().st_size)
    assert target.read_text(encoding="utf-8") == text


def test_transcode_reports_monotonic_progress(tmp_path: Path) -> None:
    # 3 MiB 触发多个分块，确保进度是连续的
    payload = "a,b\n" + "1,2\n" * (300_000)
    source = _write(tmp_path / "in.csv", payload, "utf-8")
    seen: list[float] = []
    transcode_to_utf8(
        source,
        tmp_path / "out.csv",
        "utf-8",
        total_bytes=source.stat().st_size,
        on_progress=seen.append,
    )
    assert seen, "必须上报进度"
    assert seen == sorted(seen), "进度必须单调不减"
    assert seen[-1] == pytest.approx(1.0)


def test_transcode_can_be_cancelled(tmp_path: Path) -> None:
    source = _write(tmp_path / "in.csv", "a\n" * 500_000, "utf-8")
    calls = {"n": 0}

    def cancelled() -> bool:
        calls["n"] += 1
        return calls["n"] > 1

    with pytest.raises(ImportCancelledError):
        transcode_to_utf8(
            source,
            tmp_path / "out.csv",
            "utf-8",
            total_bytes=source.stat().st_size,
            is_cancelled=cancelled,
        )


def test_transcode_replaces_undecodable_bytes(tmp_path: Path) -> None:
    """非法字节不得让整次导入失败——替换为 U+FFFD 并继续。"""
    source = tmp_path / "in.csv"
    source.write_bytes(b"a,b\n1,\xff\xfe2\n")
    target = tmp_path / "out.csv"
    transcode_to_utf8(source, target, "utf-8", total_bytes=source.stat().st_size)
    assert "\ufffd" in target.read_text(encoding="utf-8")
