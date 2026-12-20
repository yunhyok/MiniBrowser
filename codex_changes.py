"""Read-only comparison for a single Codex fileChange update.

Only the post-image of each unified diff hunk can be checked. Header paths
are never used for file access, and no patch is applied to the original.
"""

import re
from io import StringIO

_HEADER = re.compile(r"@@ -([0-9]{1,9})(?:,([0-9]{1,9}))? \+([0-9]{1,9})(?:,([0-9]{1,9}))? @@(?: .*)?")
_NO_EOL = r"\ No newline at end of file"
_INCOMPLETE = "변경 구간 정보가 불완전해 비교할 수 없습니다."


def sections(patch: str) -> list[tuple[int, list[str]]]:
    """Verify every hunk before comparing. Return zero-based post-image offsets and lines."""
    lines = patch.replace("\r\n", "\n").split("\n")
    if lines[-1] == "":
        lines.pop()
    index = 0
    if lines and lines[0].startswith("diff --git "):
        index += 1
        if index < len(lines) and lines[index].startswith("index "):
            index += 1
    if (index + 1 < len(lines) and lines[index].startswith("--- ")
            and lines[index + 1].startswith("+++ ")):
        index += 2

    result = []
    old_end = new_end = 0
    old_eof = new_eof = False
    while index < len(lines):
        header = _HEADER.fullmatch(lines[index])
        if not header or old_eof or new_eof:
            raise ValueError(_INCOMPLETE)
        old, before, new, after = (int(value or "1") for value in header.groups())
        old -= int(before > 0)
        new -= int(after > 0)
        if old < old_end or new < new_end or old - old_end != new - new_end:
            raise ValueError(_INCOMPLETE)
        old_end, new_end = old + before, new + after
        index += 1
        expected = []
        consumed = added = 0
        while index < len(lines) and not lines[index].startswith("@@"):
            line = lines[index]
            index += 1
            if not line or line[0] not in " +-":
                raise ValueError(_INCOMPLETE)
            no_eol = index < len(lines) and lines[index] == _NO_EOL
            index += int(no_eol)
            if line[0] != "+":
                if old_eof:
                    raise ValueError(_INCOMPLETE)
                old_eof = no_eol
                consumed += 1
            if line[0] != "-":
                if new_eof:
                    raise ValueError(_INCOMPLETE)
                new_eof = no_eol
                expected.append(line[1:] + ("" if no_eol else "\n"))
                added += int(line[0] == "+")
        if consumed != before or len(expected) != after:
            raise ValueError(_INCOMPLETE)
        if not added:
            # Matching adjacent context alone cannot prove a deletion took place.
            raise ValueError("변경 후 추가된 줄이 없어 이 구간은 비교할 수 없습니다.")
        result.append((new, expected))
    if not result:
        raise ValueError(_INCOMPLETE)
    return result


def compare_sections(disk: str, hunks: list[tuple[int, list[str]]]) -> str:
    """Report only mismatched lines at the given offsets. Ignore CRLF/LF differences."""
    # Unified diffs use LF boundaries. splitlines() would shift offsets for
    # form feeds and Unicode paragraph separators inside a source line.
    actual = StringIO(disk.replace("\r\n", "\n")).readlines()
    result = []
    size = 0
    for offset, expected in hunks:
        for index, new in enumerate(expected, offset):
            old = actual[index] if index < len(actual) else None
            if old == new:
                continue
            if size > 256 * 1024 or len(result) > 6000:
                return "\n".join(result + ["… 차이가 많아 일부만 표시했습니다."])
            number = index + 1
            previous = str(number) if old is not None else f"{len(actual)},0"
            result.append(f"@@ -{previous} +{number} @@")
            for prefix, line in (("-", old), ("+", new)):
                if line is not None:
                    size += len(line)
                    result.append(prefix + line.removesuffix("\n"))
                    if not line.endswith("\n"):
                        result.append("  ↳ 파일 끝에 줄 바꿈 없음")
    return "\n".join(result)
