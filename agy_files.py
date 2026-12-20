"""Local project path checks and text snapshots used by the editor and attachments."""
import os
import stat
from pathlib import Path

from PyQt6.QtCore import QIODevice, QSaveFile

PREVIEW_LIMIT = 512 * 1024


def ordinary(info):
    # Do not follow Windows junctions, cloud placeholders or other reparse points.
    return not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) & (
        stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_OFFLINE
    )


def checked_path(root: Path, path: Path, *, directory=False, allow_missing=False) -> os.stat_result | None:
    """Validate each component before descending. Never resolve a link to probe its target."""
    if not root.is_absolute() or not path.is_relative_to(root) or ".." in path.parts:
        raise ValueError("프로젝트 폴더 안의 항목만 열 수 있습니다.")
    if os.name == "nt":
        from ctypes import windll

        if (len(path.drive) != 2 or path.drive[1] != ":" or not path.drive[0].isalpha()
                or windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 5, 6)):
            raise ValueError("로컬 드라이브의 폴더만 열 수 있습니다.")
    current = Path(path.anchor)
    info = current.lstat()
    for part in path.parts[1:]:
        current /= part
        if os.name == "nt" and (":" in part or part.endswith((" ", ".")) or current.is_reserved()):
            raise ValueError("일반 파일만 열 수 있습니다.")
        if info is None:
            continue
        try:
            info = current.lstat()
        except FileNotFoundError:
            if not allow_missing or not current.is_relative_to(root) or current == root:
                raise
            # New directories may be part of a proposed patch. Still check all remaining names.
            info = None
            continue
        if not ordinary(info):
            raise ValueError("링크 또는 오프라인 파일은 열 수 없습니다.")
    if info is None:
        return None
    if not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)):
        raise ValueError("폴더 또는 파일 형식을 확인하세요.")
    return info


def read_checked(root: Path, path: Path, limit: int, too_large: str) -> bytes:
    """Read a local file after an explicit action, checking identity and size again on open."""
    expected = checked_path(root, path)
    if expected.st_size > limit:
        raise ValueError(too_large)
    with path.open("rb") as stream:
        if not os.path.samestat(expected, os.fstat(stream.fileno())):
            raise ValueError("파일이 변경되었습니다. 다시 선택하세요.")
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(too_large)
    return data


def decode_text(data: bytes) -> str:
    """Accept BOM-marked UTF-16, UTF-8 with optional BOM and legacy Korean source files."""
    try:
        if data.startswith((b"\xff\xfe", b"\xfe\xff")):
            text = data.decode("utf-16")
        else:
            try:
                text = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = data.decode("cp949")
    except UnicodeDecodeError:
        raise ValueError("지원하지 않는 문자 형식입니다.") from None
    if "\x00" in text:
        raise ValueError("지원하지 않는 바이너리 파일입니다.")
    return text


def read_text(root, path):
    data = read_checked(root, path, PREVIEW_LIMIT, "512 KiB 이하의 텍스트 파일만 미리 볼 수 있습니다.")
    return preview_text(data)


def preview_text(data):
    text = decode_text(data)
    lines = text.splitlines()
    if len(lines) > 12000:
        raise ValueError("12,000줄 이하의 파일만 미리 볼 수 있습니다.")
    if any(len(line) > 16000 for line in lines):
        raise ValueError("한 줄이 16,000자를 넘는 파일은 미리 볼 수 없습니다.")
    return text


class TextFile:
    """An explicit user edit. Never apply a diff from an agent to the file system."""

    def __init__(self, root, path):
        self.root, self.path = root, path
        self.original = self._contents()
        source = preview_text(self.original)
        self.bom = b""
        for bom, encoding in ((b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be"), (b"\xef\xbb\xbf", "utf-8")):
            if self.original.startswith(bom):
                self.bom, self.encoding = bom, encoding
                break
        else:
            self.encoding = "utf-8" if source.encode("utf-8") == self.original else "cp949"
        self.newline = "\r\n" if "\r\n" in source else "\n"
        self.text = source.replace(self.newline, "\n")
        if ("\r" in self.text or "\u2028" in source or "\u2029" in source
                or self.convert(self.text) != self.original):
            raise ValueError("원래 문자 형식이나 줄바꿈을 유지할 수 없어 미리 보기만 지원합니다.")

    def _contents(self):
        return read_checked(self.root, self.path, PREVIEW_LIMIT, "512 KiB 이하의 텍스트만 편집할 수 있습니다.")

    def convert(self, text):
        try:
            data = self.bom + text.replace("\n", self.newline).encode(self.encoding)
        except UnicodeEncodeError:
            raise ValueError(f"{self.encoding} 형식으로 저장할 수 없는 문자가 있습니다.") from None
        if len(data) > PREVIEW_LIMIT:
            raise ValueError("편집할 수 있는 크기는 512 KiB까지입니다.")
        return data

    def save(self, text):
        updated = self.convert(text)
        if updated == self.original:
            return
        preview_text(updated)
        info = checked_path(self.root, self.path)
        if info.st_nlink != 1 or not os.access(self.path, os.W_OK):
            raise ValueError("링크된 파일이나 읽기 전용 파일은 편집할 수 없습니다.")
        target = QSaveFile(str(self.path))
        target.setDirectWriteFallback(False)
        if not target.open(QIODevice.OpenModeFlag.WriteOnly):
            raise OSError("Cannot open save file")
        try:
            if target.write(updated) != len(updated):
                raise OSError("Short write")
            if self._contents() != self.original or not os.path.samestat(info, checked_path(self.root, self.path)):
                raise ValueError("다른 작업에서 원본을 변경했습니다. 편집 내용을 복사한 뒤 파일을 다시 열어 주세요.")
            if not target.commit():
                raise OSError("Could not commit file")
        finally:
            if target.isOpen():
                target.cancelWriting()
        self.original, self.text = updated, text
