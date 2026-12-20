"""Antigravity and Codex review panel. All data is synthetic and local."""

import os
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtTest import QSignalSpy, QTest
from PyQt6.QtWidgets import QApplication, QDialog, QPlainTextEdit

import agy_files as files
import agy_review as review


class ReviewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Review test"])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve() / "로컬 프로젝트"
        self.root.mkdir()
        self.panel = review.ReviewPanel(str(self.root))
        self.panel.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.panel.resize(260, 410)

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.tmp.cleanup()

    def show(self, section="files"):
        self.panel.select_section(section)
        self.panel.show()
        self.app.processEvents()

    def test_hidden_views_neither_enumerate_files_nor_compute_diff(self):
        with (patch.object(review.os, "scandir") as scan,
              patch.object(review.difflib, "unified_diff") as diff):
            self.panel.add_diff("note", "before", "after", "job")
            self.panel.set_plan([{"status": "in_progress", "content": "테스트 실행"}])
            self.show("plan")
            self.panel.hide()
            self.panel.select_section("files")
            self.app.processEvents()
            scan.assert_not_called()
            diff.assert_not_called()

    def test_files_lazy_open_expanded_preview_and_attach(self):
        root = self.root / "src"
        root.mkdir()
        p = root / "파일.txt"
        p.write_text("테스트 자료", encoding="utf-8-sig")
        panel = self.panel
        self.show()
        self.assertLessEqual(panel.minimumSizeHint().width(), 260)
        folder = panel.tree.topLevelItem(0)
        self.assertEqual(folder.childCount(), 0)
        folder.setExpanded(True)
        self.assertEqual(folder.childCount(), 1)
        panel.tree.setCurrentItem(folder)
        self.assertFalse(panel.attach_button.isEnabled())
        row = folder.child(0)
        coord = panel.tree.visualItemRect(row).center()
        QTest.mouseClick(panel.tree.viewport(), Qt.MouseButton.LeftButton, pos=coord)
        self.assertTrue(panel.open_button.isEnabled())
        self.assertTrue(panel._file_preview.isHidden())
        QTest.mouseDClick(panel.tree.viewport(), Qt.MouseButton.LeftButton, pos=coord)
        self.assertEqual(panel._file_preview.editor.toPlainText(), "테스트 자료")
        self.assertTrue(panel._file_preview.editor.isReadOnly())
        with patch.object(QDialog, "show"):
            panel._enlarge(panel._file_preview, False)
        dialog = panel.findChild(QDialog)
        self.assertEqual(dialog.findChild(QPlainTextEdit).toPlainText(), "테스트 자료")
        dialog.close()
        signal = QSignalSpy(panel.attachRequested)
        panel.attach_button.click()
        self.assertEqual(list(signal), [[str(p)]])
        p.unlink()
        panel.attach_button.click()
        panel.open_button.click()
        self.assertEqual(len(signal), 1)
        self.assertTrue(panel._file_preview.isHidden())
        panel._refresh()
        self.assertFalse(panel.attach_button.isEnabled())

    def test_explicit_save_preserves_encoding_and_line_endings(self):
        path = self.root / "본문.txt"
        for codec in ("utf-8", "utf-8-sig", "utf-16", "cp949"):
            with self.subTest(codec=codec):
                path.write_bytes("한글\r\n기존\r\n".encode(codec))
                dialog = review.FileEditor(files.TextFile(self.root, path), self.panel)
                dialog.editor.selectAll()
                dialog.editor.insertPlainText("한글\n수정\n")
                self.assertTrue(dialog.save_button.isEnabled())
                dialog.save_button.click()
                self.assertTrue(dialog.saved, dialog.note.text())
                self.assertEqual(path.read_bytes(), "한글\r\n수정\r\n".encode(codec))
                self.assertFalse(dialog.editor.document().isModified())
                dialog.close()

    def test_concurrent_change_and_invalid_encoding_never_overwrite(self):
        path = self.root / "본문.txt"
        path.write_bytes("한글".encode("cp949"))
        file = files.TextFile(self.root, path)
        with self.assertRaises(ValueError):
            file.save("😀")
        self.assertEqual(path.read_bytes(), "한글".encode("cp949"))
        path.write_bytes(b"changed elsewhere")
        with self.assertRaisesRegex(ValueError, "원본"):
            file.save("수정")
        self.assertEqual(path.read_bytes(), b"changed elsewhere")
        self.assertEqual(list(self.root.iterdir()), [path])
        path.write_bytes(b"A\r\nB\n")
        with self.assertRaises(ValueError):
            files.TextFile(self.root, path)

    def test_compare_is_explicit_local_and_read_only(self):
        path = self.root / "example.py"
        path.write_bytes(b"after")
        panel = self.panel
        panel.add_diff("example.py", "before", "after", "1")
        self.show("diff")
        panel.compare.click()
        self.assertIn("일치", panel._diff_note.text())
        path.write_bytes(b"other")
        with patch.object(panel, "_enlarge") as enlarge:
            panel.compare.click()
            self.assertIn("+after", enlarge.call_args.args[2])
            self.assertIn("-other", enlarge.call_args.args[2])
        self.assertEqual(path.read_bytes(), b"other")
        panel.add_diff("../outside", "before", "after", "2")
        QTest.qWait(100)
        panel.changes.setCurrentRow(0)
        panel.compare.click()
        self.assertIn("프로젝트 안", panel._diff_note.text())

    @unittest.skipUnless(os.name == "nt", "Windows drive paths from agy")
    def test_cli_absolute_diff_compares_inside_project_only(self):
        target = self.root / "작업 결과.txt"
        target.write_bytes(b"after\n")
        self.panel.add_diff(str(target), "before", "after", "1")
        self.panel.add_diff("/" + target.as_posix(), "before\n", "after\n", "1")
        self.assertEqual(len(self.panel._diffs), 1)
        self.show("diff")
        self.panel.compare.click()
        self.assertEqual(self.panel._diff_note.text(), "현재 디스크 파일과 제안 내용이 일치합니다.")
        self.assertEqual(self.panel._diff_preview.name.path, target.as_posix())
        for i, path in enumerate(("/" + (self.root.parent / "other.txt").as_posix(),
                                  "/" + (self.root / ".." / "other.txt").as_posix(), "//server/share/file"), 2):
            with self.subTest(path=path), patch.object(Path, "open", side_effect=AssertionError("Probed unsafe path")):
                self.panel.add_diff(path, "a", "b", str(i))
                self.panel.select_change(str(i))
                self.panel.compare.click()
                self.assertIn("프로젝트 안", self.panel._diff_note.text())

    def test_preview_bounds_encoding_and_non_text(self):
        target = self.root / "문자.txt"
        for encoding in ("cp949", "utf-16", "utf-8-sig"):
            target.write_text("프로젝트", encoding=encoding)
            self.assertEqual(files.read_text(self.root, target), "프로젝트")
        for payload in (b"\x00\x10", b"\xff\xfe\x00\x00", b"X" * (files.PREVIEW_LIMIT + 1),
                        b"X" * 20000, b"\n" * 14000):
            target.write_bytes(payload)
            with self.assertRaises(ValueError):
                files.read_text(self.root, target)

    def test_bounded_bytes_when_a_file_grows_after_selection(self):
        target = self.root / "자라는 파일"
        target.write_bytes(b"abc")
        original = target.lstat()
        self.assertEqual(files.read_checked(self.root, target, 3, "too big"), b"abc")
        with target.open("ab") as writer:
            writer.write(b"def")
        with patch.object(files, "checked_path", return_value=original), self.assertRaisesRegex(ValueError, "too big"):
            files.read_checked(self.root, target, 3, "too big")

    def test_reject_escaping_paths_and_wrong_types(self):
        outside = self.root.parent / "other.txt"
        outside.touch()
        inside = self.root / "ok.txt"
        inside.touch()
        for path in (outside, self.root / ".." / outside.name, Path("ok.txt"), self.root):
            with self.assertRaises(ValueError):
                files.checked_path(self.root, path)
        with self.assertRaises(ValueError):
            files.checked_path(self.root, inside, directory=True)
        with patch.object(files.os.path, "samestat", return_value=False), self.assertRaises(ValueError):
            files.read_text(self.root, inside)

    @unittest.skipUnless(os.name == "nt", "Windows paths")
    def test_reject_network_devices_and_streams(self):
        with patch.object(Path, "lstat", side_effect=AssertionError("network path probed")):
            for text in (r"\\server\share\x", r"\\.\pipe\abc", r"\\?\UNC\server\share\x"):
                root = Path(text)
                with self.assertRaises(ValueError):
                    files.checked_path(root, root, directory=True)
        for name in ("CON", "NUL.txt", "foo:bar", "x.", "x "):
            with self.assertRaises(ValueError):
                files.checked_path(self.root, self.root / name)

    def test_directory_link_does_not_allow_escape(self):
        outside = self.root.parent / "private"
        outside.mkdir()
        (outside / "hidden.txt").touch()
        link = self.root / "linked"
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(outside), str(link))
        else:
            link.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ValueError):
            files.checked_path(self.root, link / "hidden.txt")
        self.show()
        self.assertNotEqual(self.panel.tree.topLevelItem(0).text(0), "linked")

    def test_changes_use_protocol_data_only_and_coalesce_by_tool_and_path(self):
        panel = self.panel
        remote_name = r"\\host\share\secret"
        with patch.object(review, "checked_path", side_effect=AssertionError("unexpected file read")):
            panel.add_diff(remote_name, "old", "proposed", "tool 1")
            panel.add_diff(remote_name, "old", "latest", "tool 1")
            self.show("diff")
            self.assertEqual(panel.changes.count(), 1)
            text = panel._diff_preview.editor.toPlainText()
            self.assertIn("-old", text)
            self.assertIn("+latest", text)
            self.assertNotIn("proposed", text)
            panel._diff_preview.editor.selectAll()
            panel.add_diff(remote_name, "old", None, "tool 2")
            panel.add_diff("two.py", None, "second", "tool 2")
            panel.select_section("diff")
            self.assertEqual(panel.changes.count(), 3)
            self.assertTrue(panel._diff_preview.editor.textCursor().hasSelection())
            panel.add_diff(remote_name, "old", "updated", "tool 1")
            panel.select_section("diff")
            self.assertEqual(panel.changes.count(), 3)
            self.assertIn("+updated", panel._diff_preview.editor.toPlainText())
            panel.changes.setCurrentRow(1)
            self.assertIn("+second", panel._diff_preview.editor.toPlainText())
            panel.changes.setCurrentRow(2)
            self.assertIn("-old", panel._diff_preview.editor.toPlainText())

    def test_large_changes_bounded_without_running_matcher(self):
        panel = self.panel
        with patch.object(review.difflib, "unified_diff") as diff:
            panel.add_diff("big", "a" * (review._DIFF_LIMIT + 1), "b", "t0")
            self.show("diff")
            self.assertIn("표시할 수 없습니다", panel._diff_preview.editor.toPlainText())
            panel.add_diff("big", "a\n" * 2000, "b\n" * 2000, "t0")
            panel.select_section("diff")
            self.assertIn("생략", panel._diff_preview.editor.toPlainText())
            diff.assert_not_called()
        for idx in range(130):
            panel.add_diff("a", None, "x", str(idx))
        panel.select_section("diff")
        self.assertEqual(panel.changes.count(), 128)

    def test_codex_add_delete_are_full_files_and_never_write(self):
        panel = self.panel
        path = self.root / "본문.txt"
        path.write_bytes(b"first\nsecond\n")
        entry = {"path": str(path), "kind": {"type": "add"}, "diff": "first\n"}
        with patch.object(review, "read_text", side_effect=AssertionError("unexpected file read")):
            panel.add_codex_change(entry, "create")
            self.show("diff")
            panel.add_codex_change(dict(entry, diff="first\nsecond\n"), "create")
            panel.select_change("create")
            self.assertEqual(panel.changes.count(), 1)
            self.assertIn("추가", panel.changes.currentItem().text())
            self.assertIn("+second", panel._diff_preview.editor.toPlainText())
        panel.compare.click()
        self.assertIn("일치", panel._diff_note.text())
        panel.add_codex_change(dict(entry, kind={"type": "delete"}), "delete")
        panel.select_change("delete")
        self.assertIn("삭제", panel.changes.currentItem().text())
        self.assertIn("-first", panel._diff_preview.editor.toPlainText())
        with patch.object(panel, "_enlarge") as dialog:
            panel.compare.click()
            self.assertIn("-second", dialog.call_args.args[2])
        self.assertEqual(path.read_bytes(), b"first\nsecond\n")
        path.unlink()
        panel.compare.click()
        self.assertIn("삭제 제안과 일치", panel._diff_note.text())
        self.assertFalse(path.exists())
        self.root.rmdir()
        panel.compare.click()
        self.assertNotIn("일치", panel._diff_note.text())

    def test_codex_update_compares_only_post_image_ranges(self):
        panel = self.panel
        target = self.root / "sample.py"
        target.write_bytes(b"elsewhere\r\nnew\r\nextra\r\ncontext\r\nuntouched\r\ntail\r\n")
        body = ("--- ../never-read\n+++ //host/share\n"
                "@@ -2,2 +2,3 @@ test\n-old\n+new\n+extra\n context\n"
                "@@ -5 +6 @@\n-before\n+tail\n")
        with patch.object(review, "read_text", side_effect=AssertionError("read before user request")):
            panel.add_codex_change({"kind": {"type": "update", "move_path": None},
                                    "diff": body, "path": target.name}, "edit")
            self.show("diff")
            self.assertEqual(panel._diff_preview.editor.toPlainText(), body)
        with patch.object(panel, "_enlarge") as dialog:
            panel.compare.click()
            self.assertIn("변경 구간", panel._diff_note.text())
            self.assertIn("일치", panel._diff_note.text())
            self.assertNotIn("전체", panel._diff_note.text())
            dialog.assert_not_called()
            note = panel._diff_note.text()
            panel.add_codex_change({"path": "other", "kind": {"type": "add"}, "diff": ""}, "create")
            panel.select_section("diff")
            self.assertEqual(panel._diff_note.text(), note)
            contents = b"elsewhere\nnew\nextra\ncontext\nuntouched\noriginal\n"
            target.write_bytes(contents)
            panel.compare.click()
            comparison = dialog.call_args.args[2]
            self.assertIn("-original", comparison)
            self.assertIn("+tail", comparison)
            self.assertNotIn("untouched", comparison)
            self.assertIn("다릅니다", panel._diff_note.text())
            self.assertEqual(target.read_bytes(), contents)
        panel.select_change("expired")
        self.assertFalse(panel.compare.isEnabled())
        self.assertTrue(panel._diff_preview.isHidden())
        panel.select_change("edit")
        self.assertTrue(panel.compare.isEnabled())
        self.assertFalse(panel._diff_preview.isHidden())

    def test_codex_move_compares_destination_and_marks_missing_newline(self):
        panel = self.panel
        path = self.root / "도착.txt"
        path.write_bytes(b"added")
        patch_text = "@@ -0,0 +1 @@\n+added\n\\ No newline at end of file\n"
        panel.add_codex_change({"path": "원본.txt", "kind": {"type": "update", "move_path": str(path)},
                                "diff": patch_text}, "move")
        self.show("diff")
        self.assertIn("원본.txt → 도착.txt", panel.changes.currentItem().text())
        with patch.object(panel, "_enlarge") as dialog:
            panel.compare.click()
            self.assertIn("이동 대상", panel._diff_note.text())
            self.assertIn("변경 구간", panel._diff_note.text())
            self.assertIn("일치", panel._diff_note.text())
            dialog.assert_not_called()
            path.write_bytes(b"added\n")
            panel.compare.click()
            self.assertIn("줄 바꿈 없음", dialog.call_args.args[2])
        path.unlink()
        panel.compare.click()
        self.assertNotIn("일치", panel._diff_note.text())

    def test_codex_incomplete_or_oversize_patches_cannot_report_match(self):
        panel = self.panel
        self.show("diff")
        cases = ("", "only text", "@@ -1 +1 @@\n-old\n", "@@ -1 +1,2 @@\n-old\n+new\n",
                 "@@ -1 +0,0 @@\n-old\n", "@@ -1,2 +1 @@\n same\n-old\n",
                 "@@ -1 +1 @@\n-a\n+b\n@@ -1 +1 @@\n-a\n+b\n",
                 "@@ -1 +1 @@\n-a\n+b\nunknown\n", "@@ -1 +1 @@\n-a\n+b\n@@ ...",
                 "a" * (review._DIFF_LIMIT + 1), "+" * 16001, "\n" * 6001, "\u2029" * 6001, "\x00")
        for text in cases:
            with self.subTest(start=text[:20]), patch.object(review, "read_text") as read:
                panel.add_codex_change({"path": "test.py", "kind": {"type": "update"}, "diff": text}, "s")
                panel.select_change("s")
                panel.compare.click()
                read.assert_not_called()
                self.assertNotIn("일치합니다", panel._diff_note.text())
                if panel.compare.isEnabled():
                    self.assertIn("비교할 수 없습니다", panel._diff_note.text())

    def test_codex_move_and_updates_reject_escaping_paths_and_links(self):
        panel = self.panel
        self.show("diff")
        outside = self.root.parent / "outside"
        outside.mkdir()
        (outside / "secret").touch()
        link = self.root / "link"
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(outside), str(link))
        else:
            link.symlink_to(outside, target_is_directory=True)
        (self.root / "safe").touch()
        unsafe = ["../outside/secret", str(outside / "secret"), "link/secret", "//host/share/x"]
        if os.name == "nt":
            unsafe += [r"\\.\pipe\a", "NUL.txt", "x:ads", "C:safe"]
        for name in unsafe:
            for start, end in ((name, None), ("safe", name), (name, "safe")):
                with self.subTest(start=start, end=end), patch.object(Path, "open") as opened:
                    panel.add_codex_change({"path": start, "kind": {"type": "update", "move_path": end},
                                            "diff": "@@ -1 +1 @@\n-a\n+b\n"}, "s")
                    panel.select_change("s")
                    panel.compare.click()
                    self.assertIn("프로젝트 안", panel._diff_note.text())
                    opened.assert_not_called()

    def test_codex_rechecks_file_state_at_first_click_and_on_repeat(self):
        panel = self.panel
        name = self.root / "작업 파일.txt"
        name.write_bytes(b"elsewhere\nactual\n")
        panel.add_codex_change({"path": str(name), "kind": {"type": "update"},
                                "diff": "@@ -2 +2 @@\n-old\n+actual\n"}, "s")
        self.show("diff")
        panel.compare.click()
        self.assertIn("일치", panel._diff_note.text())
        lstat = Path.lstat
        for flag in (stat.FILE_ATTRIBUTE_OFFLINE, stat.FILE_ATTRIBUTE_REPARSE_POINT):
            info = SimpleNamespace(st_mode=stat.S_IFREG, st_file_attributes=flag)
            with (self.subTest(flag=flag),
                  patch.object(Path, "lstat", lambda p, state=info: state if p == name else lstat(p)),
                  patch.object(Path, "open") as opened):
                panel.compare.click()
                self.assertNotIn("일치", panel._diff_note.text())
                opened.assert_not_called()
        name.write_bytes(b"elsewhere\factual\n")
        with patch.object(panel, "_enlarge") as dialog:
            panel.compare.click()
            self.assertIn("다릅니다", panel._diff_note.text())
            self.assertIn("+actual", dialog.call_args.args[2])

    def test_codex_malformed_names_are_not_rewritten_into_other_paths(self):
        panel = self.panel
        self.show("diff")
        for value in (None, "", "..\nname", "name\0other", "a" * 4097, ["invalid"]):
            panel.add_codex_change({"path": value, "kind": {"type": "add"}, "diff": "abc"}, "broken")
            if value is not None:
                panel.add_codex_change({"path": "test", "kind": {"type": "update", "move_path": value},
                                        "diff": ""}, "missing")
        panel.select_section("diff")
        self.assertEqual(panel.changes.count(), 0)
        self.assertFalse(panel.compare.isEnabled())

    def test_plan_status_and_html_safety(self):
        panel = self.panel
        untrusted = '<img src="https://invalid.example/image">'
        panel.set_plan([{"content": untrusted, "status": "completed"},
                        {"content": "작업", "priority": "high", "status": "in_progress"},
                        {"content": "검토", "status": "pending"}])
        self.show("plan")
        self.assertEqual((panel._progress.value(), panel._progress.maximum()), (1, 3))
        self.assertIn(untrusted, panel.plan.toPlainText())
        self.assertIn("진행 중", panel.plan.toPlainText())
        self.assertIn("대기", panel.plan.toPlainText())
        self.assertTrue(panel.plan.isReadOnly())
        panel.set_plan([])
        panel.select_section("plan")
        self.assertTrue(panel._progress.isHidden())
        self.assertEqual(panel.plan.toPlainText(), "")


if __name__ == "__main__":
    unittest.main()
