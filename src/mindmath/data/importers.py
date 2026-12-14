"""CSV/TSV 导入流水线前半段：探测与转码（方案 §7.5）。

为什么不直接让 DuckDB 读原始文件：

1. **编码**。中文 CSV 常见 GB18030，而 ``read_csv`` 只处理 UTF-8 系。与其依赖扩展，
   不如在流式转码时统一成 UTF-8——顺便获得精确的进度与取消能力。
2. **进度**。``read_csv`` 是一次性调用，无法报告中间进度，GB 级文件会长时间静默。
3. **可解释性**。探测结果（编码、分隔符）会写入数据集元数据，用户能看到
   「这个文件被识别为 GB18030 + 制表符」，而不是遇到乱码时无从下手。
"""

from __future__ import annotations

import codecs
import contextlib
import csv
import io
import logging
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

__all__ = [
    "DELIMITER_CANDIDATES",
    "ImportCancelledError",
    "ImportPlan",
    "detect_delimiter",
    "detect_encoding",
    "plan_import",
    "transcode_to_utf8",
]

DELIMITER_CANDIDATES: tuple[str, ...] = (",", "\t", ";", "|")

_CHUNK = 1024 * 1024  # 1 MiB


@dataclass(frozen=True, slots=True)
class ImportPlan:
    """探测得到的导入参数。"""

    encoding: str
    delimiter: str


class ImportCancelledError(RuntimeError):
    """导入被用户取消。"""


def detect_encoding(sample: bytes) -> str:
    """按 BOM → UTF-8 → GB18030 的顺序判定编码。

    返回值可直接交给 ``codecs.getincrementaldecoder``。
    """
    if sample.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    if sample.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf-16"
    try:
        sample.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        try:
            sample.decode("gb18030", errors="strict")
        except UnicodeDecodeError:
            logger.warning("样本无法以 UTF-8 或 GB18030 解码，回退 UTF-8 并替换非法字节")
            return "utf-8"
        logger.info("检测到 GB18030 编码（非 UTF-8 的中文 CSV 常见编码）")
        return "gb18030"
    return "utf-8"


def _count_unquoted(line: str, char: str) -> int:
    """统计未被双引号包裹的分隔符出现次数。"""
    in_quotes = False
    count = 0
    for ch in line:
        if ch == '"':
            in_quotes = not in_quotes
        elif ch == char and not in_quotes:
            count += 1
    return count


def _field_counts(text: str, delimiter: str) -> list[int]:
    """用 csv 规则（含引号处理）统计每行的字段数。"""
    counts: list[int] = []
    with contextlib.suppress(csv.Error):
        reader = csv.reader(io.StringIO(text), delimiter=delimiter)
        for index, row in enumerate(reader):
            if index >= 20:
                break
            if row:
                counts.append(len(row))
    return counts


def detect_delimiter(text_sample: str) -> str:
    """在候选分隔符中选出最能**稳定解释行结构**的那个。

    判据不是「出现次数最多」，而是「切出来的列数在多数行上一致且 ≥ 2」。
    两者差别很实际：欧洲式 CSV 用分号分列、用逗号作小数点
    （``温度;压力`` / ``20,5;1,01``），此时逗号出现次数更多，但只有分号能
    给出稳定的 2 列——按次数判会选错，按一致性判才对。
    """
    lines = [line for line in text_sample.splitlines() if line.strip()][:20]
    if not lines:
        return ","

    sample = "\n".join(lines)
    best_char = ","
    best_score = (-1, -1, -1)
    for char in DELIMITER_CANDIDATES:
        counts = _field_counts(sample, char)
        multi = [count for count in counts if count >= 2]
        if multi:
            modal_value, modal_freq = Counter(multi).most_common(1)[0]
            score = (len(multi), modal_freq, modal_value)
        else:
            score = (0, 0, 0)
        if score > best_score:
            best_score = score
            best_char = char

    return "," if best_score[0] == 0 else best_char


def plan_import(sample: bytes) -> ImportPlan:
    """根据文件头部样本给出导入计划。"""
    encoding = detect_encoding(sample)
    try:
        text = sample.decode(encoding, errors="replace")
    except LookupError:  # pragma: no cover - 编码名不受支持时
        text = sample.decode("utf-8", errors="replace")
    return ImportPlan(encoding=encoding, delimiter=detect_delimiter(text))


def transcode_to_utf8(
    source: Path,
    target: Path,
    encoding: str,
    *,
    total_bytes: int,
    on_progress: Callable[[float], None] | None = None,
    is_cancelled: Callable[[], bool] | None = None,
) -> int:
    """把任意编码的文本文件流式转码为 UTF-8，返回写出的字节数。

    每读一个分块就报告一次进度，因此 GB 级文件也能给出连续进度。
    """
    decoder = codecs.getincrementaldecoder(encoding)(errors="replace")
    total_bytes = max(total_bytes, 1)
    written = 0
    seen = 0
    target.parent.mkdir(parents=True, exist_ok=True)

    with source.open("rb") as src, target.open("wb") as dst:
        while True:
            if is_cancelled is not None and is_cancelled():
                raise ImportCancelledError("导入已取消")
            chunk = src.read(_CHUNK)
            if not chunk:
                break
            seen += len(chunk)
            text = decoder.decode(chunk)
            if text:
                payload = text.encode("utf-8")
                dst.write(payload)
                written += len(payload)
            if on_progress is not None:
                on_progress(min(seen / total_bytes, 1.0))
        tail = decoder.decode(b"", final=True)
        if tail:
            payload = tail.encode("utf-8")
            dst.write(payload)
            written += len(payload)

    if on_progress is not None:
        on_progress(1.0)
    return written
