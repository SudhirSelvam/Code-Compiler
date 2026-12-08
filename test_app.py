r"""Run with .venv\Scripts\python.exe -m unittest -v test_app."""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtTest import QTest
from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication, QMessageBox

import storage
from code_runner import CaseResult, run_cases
from desktop_app import CodePracticeWindow, resource_path
from question_format import PackageFormatError, parse_package


EXAMPLE = resource_path("examples/sum_two_numbers.txt").read_text(encoding="utf-8")
SOLUTION = "a, b = map(int, input().split()); print(a + b)"
BUNDLED_APP = next((
    executable for executable in sorted(resource_path("dist").glob("*/CodePracticeStudio*.exe"), key=lambda path: path.stat().st_mtime, reverse=True)
    if (executable.parent / "python_exec_runner.exe").is_file()
), None)


class AppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.patches = [
            patch.object(storage, "DATA_DIR", root),
            patch.object(storage, "QUESTIONS_FILE", root / "questions.json"),
            patch.object(storage, "ATTEMPTS_FILE", root / "attempts.json"),
        ]
        for item in self.patches:
            item.start()
        self.window = CodePracticeWindow()

    def tearDown(self):
        if self.window.worker:
            self.window.worker.wait()
            self.app.processEvents()
        if self.window.playground_worker:
            self.window.playground_worker.wait()
            self.app.processEvents()
        self.window.close()
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    def test_package_validation(self):
        question = parse_package(EXAMPLE)
        self.assertEqual(len(question["samples"]), 2)
        self.assertEqual(len(question["hidden_tests"]), 5)
        with self.assertRaises(PackageFormatError):
            parse_package("[TITLE]\nIncomplete")

    def test_progress_table_fills_width(self):
        window = self.window
        storage.save_attempt({"id": "layout", "title": "Find the Second Largest Element in an Array"}, "Java", 0, 6)
        window.show()
        QTest.qWait(30)
        window.show_page(3)
        for width in (1180, 1600):
            window.resize(width, 900)
            QTest.qWait(30)
            window.refresh_progress()
            QTest.qWait(30)
            table = window.attempt_table
            self.assertGreaterEqual(sum(table.columnWidth(i) for i in range(5)), table.viewport().width() - 2)
            self.assertGreater(table.columnWidth(0), max(table.columnWidth(i) for i in range(1, 5)))

    def test_editor_bracket_pairing(self):
        for editor in (self.window.editor, self.window.playground_editor):
            editor.setEnabled(True)
            for opening, closing in editor.pairs.items():
                editor.clear()
                QTest.keyClicks(editor, opening)
                self.assertEqual(editor.toPlainText(), opening + closing)
                self.assertEqual(editor.textCursor().position(), 1)
                QTest.keyClicks(editor, "x" + closing)
                self.assertEqual(editor.toPlainText(), opening + "x" + closing)
            editor.clear()
            QTest.keyClicks(editor, "([{}])")
            self.assertEqual(editor.toPlainText(), "([{}])")
            editor.clear()
            QTest.keyClicks(editor, "(")
            QTest.keyClick(editor, Qt.Key.Key_Backspace)
            self.assertEqual(editor.toPlainText(), "")
            editor.undo()
            self.assertEqual(editor.toPlainText(), "()")
            editor.setPlainText("hello 🌍")
            editor.selectAll()
            QTest.keyClicks(editor, '"')
            self.assertEqual(editor.toPlainText(), '"hello 🌍"')
            self.assertEqual(editor.textCursor().selectedText(), "hello 🌍")
            editor.setPlainText("\\")
            editor.moveCursor(QTextCursor.MoveOperation.End)
            QTest.keyClicks(editor, '"')
            self.assertEqual(editor.toPlainText(), '\\"')

    def test_editor_indentation(self):
        editor = self.window.playground_editor
        editor.clear()
        QTest.keyClicks(editor, "{")
        QTest.keyClick(editor, Qt.Key.Key_Return)
        self.assertEqual(editor.toPlainText(), "{\n    \n}")
        self.assertEqual(editor.textCursor().position(), 6)
        editor.setPlainText("if True:")
        editor.moveCursor(QTextCursor.MoveOperation.End)
        QTest.keyClick(editor, Qt.Key.Key_Return)
        self.assertEqual(editor.toPlainText(), "if True:\n    ")
        QTest.keyClick(editor, Qt.Key.Key_Tab)
        self.assertTrue(editor.toPlainText().endswith("\n        "))
        QTest.keyClick(editor, Qt.Key.Key_Backtab)
        self.assertTrue(editor.toPlainText().endswith("\n    "))
        editor.setPlainText("one\ntwo")
        editor.selectAll()
        QTest.keyClick(editor, Qt.Key.Key_Tab)
        self.assertEqual(editor.toPlainText(), "    one\n    two")
        QTest.keyClick(editor, Qt.Key.Key_Backtab)
        self.assertEqual(editor.toPlainText(), "one\ntwo")

    def test_language_syntax_colors(self):
        editor = self.window.playground_editor
        highlighter = self.window.playground_highlighter

        def color_at(line_number, token):
            block = editor.document().findBlockByNumber(line_number)
            index = block.text().index(token)
            position = len(block.text()[:index].encode("utf-16-le")) // 2
            return next(item.format.foreground().color().name() for item in block.layout().formats() if item.start <= position < item.start + item.length)

        self.window.playground_language.setCurrentText("Java")
        editor.setPlainText('public class Main {\nString message = "Hello"; // note\nint n = 42; Math.max(n, 2);\n/* comment\nint hidden = 9;\n*/ return;\n}')
        highlighter.rehighlight()
        for line, token, kind in [(0, "public", "keyword"), (0, "Main", "type"), (1, "message", "word"), (1, '"Hello"', "string"), (1, "//", "comment"), (2, "42", "number"), (2, "max", "function"), (4, "int", "comment"), (5, "return", "control")]:
            self.assertEqual(color_at(line, token), highlighter.colors[kind])
        self.window.playground_language.setCurrentText("Python")
        editor.setPlainText('value = 8 // 2 # note\ntext = """hello\nif 123\nworld"""\ntext = "🌍"; print(42)')
        highlighter.rehighlight()
        for line, token, kind in [(0, "//", "operator"), (0, "#", "comment"), (2, "if", "string"), (4, "print", "function"), (4, "42", "number")]:
            self.assertEqual(color_at(line, token), highlighter.colors[kind])
        self.window.playground_language.setCurrentText("C")
        editor.setPlainText('#include "demo.h"\n/* note\nint ignored;\n*/ int main(void) { return 0; }')
        highlighter.rehighlight()
        for line, token, kind in [(0, "#include", "directive"), (0, '"demo.h"', "string"), (2, "int", "comment"), (3, "int", "type"), (3, "main", "function"), (3, "return", "control")]:
            self.assertEqual(color_at(line, token), highlighter.colors[kind])

    def test_playground_run_compile_and_save(self):
        window = self.window
        window.show_page(5)
        source = "print(int(input()) * 2)"
        window.playground_editor.setPlainText(source)
        window.playground_input.setPlainText("21")
        window.playground_language.setCurrentText("Java")
        window.playground_language.setCurrentText("Python")
        self.assertEqual(window.playground_editor.toPlainText(), source)
        for compile_only in (True, False):
            window.start_playground(compile_only)
            for _ in range(500):
                QTest.qWait(20)
                if window.playground_run.isEnabled():
                    break
            self.assertTrue(window.playground_worker.wait(5000))
            self.assertEqual(window.playground_output.toPlainText(), "Syntax check passed." if compile_only else "42\n")
        path = Path(self.temp.name) / "answer.py"
        with patch("desktop_app.QFileDialog.getSaveFileName", return_value=(str(path), "")):
            window.save_playground_code()
        self.assertEqual(path.read_text(encoding="utf-8"), source)
        with patch("desktop_app.QFileDialog.getSaveFileName", return_value=("", "")):
            window.save_playground_code()
        self.assertEqual(path.read_text(encoding="utf-8"), source)
        missing = Path(self.temp.name) / "missing" / "answer.py"
        with patch("desktop_app.QFileDialog.getSaveFileName", return_value=(str(missing), "")), patch.object(QMessageBox, "critical") as alert:
            window.save_playground_code()
            alert.assert_called_once()
        self.assertFalse(missing.exists())

    def test_compile_without_running(self):
        with patch("code_runner.subprocess.run") as process:
            result = run_cases("Python", "raise RuntimeError('must not run')", [{}], compile_only=True)[0]
            self.assertTrue(result.passed)
            process.assert_not_called()
        self.assertTrue(run_cases("Python", "if :", [{}], compile_only=True)[0].error)
        if shutil.which("javac"):
            self.assertTrue(run_cases("Java", "public class Main {}", [{}], compile_only=True)[0].passed)

    def test_open_playground_code(self):
        window = self.window
        for suffix, language, content in [(".py", "Python", "print('hello')\n"), (".java", "Java", "public class Main {}"), (".c", "C", "int main(void) { return 0; }")]:
            path = Path(self.temp.name) / ("source" + suffix)
            path.write_text(content, encoding="utf-8-sig")
            with patch("desktop_app.QFileDialog.getOpenFileName", return_value=(str(path), "")):
                window.open_playground_code()
            self.assertEqual(window.playground_language.currentText(), language)
            self.assertEqual(window.playground_editor.toPlainText(), content)
        window.playground_editor.setPlainText("unsaved code")
        with patch("desktop_app.QFileDialog.getOpenFileName", return_value=(str(path), "")), patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            window.open_playground_code()
        self.assertEqual(window.playground_editor.toPlainText(), "unsaved code")
        with patch("desktop_app.QFileDialog.getOpenFileName", return_value=(str(path), "")), patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            window.open_playground_code()
        self.assertEqual(window.playground_editor.toPlainText(), content)
        for bad_path in [Path(self.temp.name) / "missing.py", Path(self.temp.name) / "bad.txt"]:
            with patch("desktop_app.QFileDialog.getOpenFileName", return_value=(str(bad_path), "")), patch.object(QMessageBox, "critical") as alert:
                window.open_playground_code()
                alert.assert_called_once()
            self.assertEqual(window.playground_editor.toPlainText(), content)
        for bad_content in (b"\xff", b"x" * 60_001):
            invalid = Path(self.temp.name) / "invalid.py"
            invalid.write_bytes(bad_content)
            with patch("desktop_app.QFileDialog.getOpenFileName", return_value=(str(invalid), "")), patch.object(QMessageBox, "critical") as alert:
                window.open_playground_code()
                alert.assert_called_once()
            self.assertEqual(window.playground_editor.toPlainText(), content)
        with patch("desktop_app.QFileDialog.getOpenFileName", return_value=("", "")):
            window.open_playground_code()
        self.assertEqual(window.playground_editor.toPlainText(), content)

    def test_editor_line_numbers(self):
        editor = self.window.editor
        self.window.show()
        editor.setPlainText("one\ntwo\nthree")
        self.app.processEvents()
        narrow = editor.line_numbers.width()
        self.assertEqual(editor.blockCount(), 3)
        editor.setPlainText("\n".join(f"line {i}" for i in range(1, 151)))
        self.app.processEvents()
        self.assertGreater(editor.line_numbers.width(), narrow)
        editor.verticalScrollBar().setValue(editor.verticalScrollBar().maximum())
        self.app.processEvents()
        self.assertGreater(editor.firstVisibleBlock().blockNumber(), 0)
        self.assertEqual(editor.line_numbers.y(), editor.viewport().y())
        self.assertEqual(editor.line_numbers.height(), editor.viewport().height())
        self.assertEqual(editor.line_numbers.geometry().right() + 1, editor.viewport().x())
        self.assertEqual(editor.toPlainText().splitlines()[0], "line 1")
        editor.clear()
        self.app.processEvents()
        self.assertEqual(editor.blockCount(), 1)
        self.assertEqual(editor.line_numbers.width(), narrow)

    def test_import_edit_and_practice(self):
        window = self.window
        self.assertFalse(window.run_button.isEnabled())
        window.load_example()
        window.parse_current_package()
        self.assertTrue(window.save_question_button.isEnabled())
        window.package_editor.appendPlainText("\n# changed")
        self.assertFalse(window.save_question_button.isEnabled())
        window.save_parsed_question()
        self.assertEqual(storage.list_questions(), [])
        window.load_example()
        window.parse_current_package()
        window.save_parsed_question()
        self.assertEqual(len(storage.list_questions()), 1)
        window.language_combo.setCurrentText("Python")
        window.editor.setPlainText(SOLUTION)
        window.language_combo.setCurrentText("Java")
        window.language_combo.setCurrentText("Python")
        self.assertEqual(window.editor.toPlainText(), SOLUTION)
        window.show_page(1)
        window.show_page(0)
        window.language_combo.setCurrentText("Python")
        self.assertEqual(window.editor.toPlainText(), SOLUTION)
        for hidden, expected in [(False, "Accepted  ·  2/2 sample tests passed"), (True, "Accepted  ·  5/5 hidden tests passed")]:
            window.start_run(hidden)
            self.assertFalse(window.run_button.isEnabled())
            for _ in range(1000):
                QTest.qWait(20)
                if window.run_button.isEnabled():
                    break
            self.assertEqual(window.result_heading.text(), expected)
            self.assertTrue(window.run_button.isEnabled())
            # The result signal can arrive before the worker thread finishes unwinding.
            self.assertTrue(window.worker.wait(5000))
        self.assertEqual(storage.list_attempts()[0]["passed"], 5)
        self.assertEqual(window.metric_values["Submissions"].text(), "1")

    def test_correct_and_wrong_case_details(self):
        window = self.window
        window.pending_question = parse_package(EXAMPLE)
        results = [CaseResult(True, actual="7\n"), CaseResult(False, actual="<wrong>")]
        window.show_run_results(results, False)
        self.assertEqual(window.result_heading.text(), "Wrong Answer  ·  1/2 sample tests passed")
        self.assertEqual(window.case_tabs.count(), 2)
        self.assertEqual(window.case_tabs.currentIndex(), 1)
        self.assertIn("<wrong>", window.results_text.toPlainText())
        self.assertIn("-2 8", window.results_text.toPlainText())
        self.assertIn("Expected", window.results_text.toPlainText())
        self.assertEqual(window.case_tabs.tabTextColor(1).name(), "#ff6565")
        window.case_tabs.setCurrentIndex(0)
        self.assertIn("Correct", window.results_text.toPlainText())
        self.assertIn("3 4", window.results_text.toPlainText())
        self.assertEqual(window.case_tabs.tabTextColor(0).name(), "#45d483")
        window.show_run_results([CaseResult(False, error="Time limit exceeded", timed_out=True)], False)
        self.assertTrue(window.result_heading.text().startswith("Time Limit Exceeded"))
        window.show_run_results([CaseResult(False, error="Syntax error")], False)
        self.assertIn("Syntax error", window.results_text.toPlainText())
        window.refresh_practice()
        self.assertEqual(window.case_tabs.count(), 0)

    def test_hidden_case_privacy(self):
        window = self.window
        window.pending_question = parse_package(EXAMPLE)
        window.pending_language = "Python"
        window.show_run_results([CaseResult(False, actual="PRIVATE OUTPUT", error="PRIVATE ERROR")], True)
        text = window.results_text.toPlainText()
        self.assertIn("kept private", text)
        self.assertNotIn("PRIVATE", text)
        self.assertEqual(window.case_tabs.count(), 1)
        self.assertEqual(storage.list_attempts()[0]["passed"], 0)

    def test_close_during_run(self):
        with patch.object(self.window, "worker") as worker, patch.object(QMessageBox, "information"):
            worker.isRunning.return_value = True
            self.window.show()
            self.assertFalse(self.window.close())
            self.assertTrue(self.window.isVisible())

    def test_python_execution(self):
        cases = parse_package(EXAMPLE)["samples"]
        self.assertTrue(all(r.passed for r in run_cases("Python", SOLUTION, cases)))
        self.assertFalse(run_cases("Python", "print(0)", cases)[0].passed)
        self.assertTrue(run_cases("Python", "raise ValueError('bad')", cases[:1])[0].error)
        self.assertTrue(run_cases("Python", "while True: pass", cases[:1], timeout=1)[0].timed_out)

    @unittest.skipUnless(shutil.which("javac") and shutil.which("java"), "JDK unavailable")
    def test_java_execution(self):
        question = parse_package(EXAMPLE)
        source = question["starter_code"]["Java"].replace("System.out.println(0)", "System.out.println(a + b)")
        self.assertTrue(all(r.passed for r in run_cases("Java", source, question["samples"])))

    def test_compiler_failure(self):
        with patch("code_runner.shutil.which", return_value="missing-compiler"), patch(
            "code_runner.subprocess.run", side_effect=OSError("Compiler unavailable")
        ):
            results = run_cases("C", "int main(void) { return 0; }", [{"input": "", "output": ""}])
        self.assertEqual(results[0].error, "Compiler unavailable")

    @unittest.skipUnless(BUNDLED_APP, "Build the Windows app first")
    def test_bundled_python(self):
        source = (
            "import math, collections, heapq, itertools, functools, bisect, statistics, "
            "json, re, string, queue, decimal, fractions, random\n" + SOLUTION
        )
        with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", str(BUNDLED_APP)):
            results = run_cases("Python", source, parse_package(EXAMPLE)["samples"])
        self.assertTrue(all(r.passed for r in results), results)


if __name__ == "__main__":
    unittest.main()
