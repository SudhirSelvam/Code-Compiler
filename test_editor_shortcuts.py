"""Exercise actual keyboard events, including multiple cursors and single-action Undo."""

import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from desktop_app import CodeEditor, CodeHighlighter


CTRL = Qt.KeyboardModifier.ControlModifier
ALT = Qt.KeyboardModifier.AltModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier


class ShortcutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.editor = CodeEditor()
        self.highlighter = CodeHighlighter(self.editor.document())

    def tearDown(self):
        self.editor.close()

    def key(self, key, modifiers=Qt.KeyboardModifier.NoModifier):
        QTest.keyClick(self.editor, key, modifiers)

    def add_down(self, count=1):
        for _ in range(count):
            self.key(Qt.Key.Key_Down, CTRL | ALT)

    def test_multiple_cursors_insert_undo_redo(self):
        self.editor.setPlainText("one\ntwo\nthree")
        self.add_down(2)
        self.assertEqual(len(self.editor._extra_cursors), 2)
        QTest.keyClicks(self.editor, "X")
        self.assertEqual(self.editor.toPlainText(), "Xone\nXtwo\nXthree")
        self.key(Qt.Key.Key_Z, CTRL)
        self.assertEqual(self.editor.toPlainText(), "one\ntwo\nthree")
        self.key(Qt.Key.Key_Y, CTRL)
        self.assertEqual(self.editor.toPlainText(), "Xone\nXtwo\nXthree")
        self.editor.setPlainText("a\nb\nc\nd")
        self.editor.moveCursor(QTextCursor.MoveOperation.End)
        for _ in range(3):
            self.key(Qt.Key.Key_Up, CTRL | ALT)
        QTest.keyClicks(self.editor, "!")
        self.assertEqual(self.editor.toPlainText(), "a!\nb!\nc!\nd!")

    def test_multiple_cursors_pairs_and_escape(self):
        self.editor.setPlainText("\n\n")
        self.add_down(2)
        QTest.keyClicks(self.editor, "()")
        self.assertEqual(self.editor.toPlainText(), "()\n()\n()")
        self.key(Qt.Key.Key_Z, CTRL)
        self.assertEqual(self.editor.toPlainText(), "\n\n")
        self.add_down(2)
        self.key(Qt.Key.Key_Escape)
        self.assertFalse(self.editor._extra_cursors)
        QTest.keyClicks(self.editor, "x")
        self.assertEqual(self.editor.toPlainText().count("x"), 1)
        self.editor.setPlainText("one\ntwo\nthree")
        self.add_down(2)
        self.key(Qt.Key.Key_Slash, CTRL)
        self.assertEqual(self.editor.toPlainText(), "# one\n# two\n# three")
        self.key(Qt.Key.Key_Slash, CTRL)
        self.assertEqual(self.editor.toPlainText(), "one\ntwo\nthree")

    def test_multiple_cursors_clipboard_and_cut(self):
        self.editor.setPlainText("one\ntwo\nthree")
        self.add_down(2)
        self.key(Qt.Key.Key_C, CTRL)
        self.assertEqual(QApplication.clipboard().text(), "one\ntwo\nthree")
        self.key(Qt.Key.Key_X, CTRL)
        self.assertEqual(self.editor.toPlainText(), "")
        self.key(Qt.Key.Key_Z, CTRL)
        self.assertEqual(self.editor.toPlainText(), "one\ntwo\nthree")
        self.editor.setPlainText("\n\n")
        self.add_down(2)
        QApplication.clipboard().setText("a\nb\nc")
        self.key(Qt.Key.Key_V, CTRL)
        self.assertEqual(self.editor.toPlainText(), "a\nb\nc")
        self.key(Qt.Key.Key_Z, CTRL)
        self.assertEqual(self.editor.toPlainText(), "\n\n")

    def test_overlapping_selections_are_merged(self):
        self.editor.setPlainText("one\ntwo\nthree")
        self.add_down(2)
        self.key(Qt.Key.Key_End)
        self.key(Qt.Key.Key_Home, CTRL | SHIFT)
        QTest.keyClicks(self.editor, "x")
        self.assertEqual(self.editor.toPlainText(), "x")
        self.key(Qt.Key.Key_Z, CTRL)
        self.assertEqual(self.editor.toPlainText(), "one\ntwo\nthree")

    def test_move_duplicate_and_comments(self):
        self.editor.setPlainText("one\n🌍 two\nthree")
        self.key(Qt.Key.Key_Down)
        self.key(Qt.Key.Key_Up, ALT)
        self.assertEqual(self.editor.toPlainText(), "🌍 two\none\nthree")
        self.key(Qt.Key.Key_Down, ALT | SHIFT)
        self.assertEqual(self.editor.toPlainText(), "🌍 two\n🌍 two\none\nthree")
        self.key(Qt.Key.Key_Z, CTRL)
        self.assertEqual(self.editor.toPlainText(), "🌍 two\none\nthree")
        self.editor.selectAll()
        self.key(Qt.Key.Key_Slash, CTRL)
        self.assertEqual(self.editor.toPlainText(), "# 🌍 two\n# one\n# three")
        self.key(Qt.Key.Key_Slash, CTRL)
        self.assertEqual(self.editor.toPlainText(), "🌍 two\none\nthree")
        self.highlighter.set_language("Java")
        self.editor.selectAll()
        self.key(Qt.Key.Key_Slash, CTRL)
        self.assertTrue(self.editor.toPlainText().startswith("// 🌍 two"))

    def test_find_replace_and_file_signals(self):
        self.editor.setPlainText("one two two")
        with patch("desktop_app.QInputDialog.getText", return_value=("two", True)):
            self.key(Qt.Key.Key_F, CTRL)
        self.assertEqual(self.editor.textCursor().selectionStart(), 4)
        self.key(Qt.Key.Key_F3)
        self.assertEqual(self.editor.textCursor().selectionStart(), 8)
        self.key(Qt.Key.Key_F3)
        self.assertEqual(self.editor.textCursor().selectionStart(), 4)
        with patch("desktop_app.QInputDialog.getText", side_effect=[("two", True), ("🌍", True)]), patch("desktop_app.QMessageBox.information"):
            self.key(Qt.Key.Key_H, CTRL)
        self.assertEqual(self.editor.toPlainText(), "one 🌍 🌍")
        self.key(Qt.Key.Key_Z, CTRL)
        self.assertEqual(self.editor.toPlainText(), "one two two")
        calls = []
        self.editor.save_requested.connect(lambda: calls.append("save"))
        self.editor.open_requested.connect(lambda: calls.append("open"))
        self.key(Qt.Key.Key_S, CTRL)
        self.key(Qt.Key.Key_O, CTRL)
        self.assertEqual(calls, ["save", "open"])

    def test_readonly_editor_rejects_edits(self):
        self.editor.setPlainText("one\ntwo")
        self.editor.setReadOnly(True)
        self.add_down()
        QTest.keyClicks(self.editor, "x")
        self.assertEqual(self.editor.toPlainText(), "one\ntwo")
        self.assertFalse(self.editor._extra_cursors)


if __name__ == "__main__":
    unittest.main()
