"""Execution, playback, and hidden-test privacy checks for dry runs."""

import os
import shutil
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication
from dry_run import run_trace, TraceResult
from desktop_app import CodePracticeWindow, DryRunDialog
from question_format import parse_package
from test_app import EXAMPLE


class DryRunTests(unittest.TestCase):
    def test_python_input_loops_and_functions(self):
        source = "def twice(x):\n    return x * 2\nn = int(input())\ntotal = 0\nfor i in range(n):\n    total += twice(i)\nprint(total)\n"
        result = run_trace("Python", source, "4")
        self.assertEqual(result.error, "")
        self.assertEqual(result.output, "12\n")
        self.assertEqual(result.steps[-1]["locals"]["total"]["value"], "12")
        self.assertTrue(any(step["function"] == "twice" for step in result.steps))
        self.assertTrue(any(step["locals"].get("total", {}).get("value") == "0" for step in result.steps))

    def test_python_errors_limits_and_safe_preview(self):
        self.assertIn("SyntaxError", run_trace("Python", "if :", "").error)
        failed = run_trace("Python", "x=0\nprint(1/x)", "")
        self.assertIn("ZeroDivisionError", failed.error)
        self.assertTrue(failed.steps)
        limited = run_trace("Python", "while True:\n    pass", "")
        self.assertTrue(limited.limited)
        self.assertEqual(len(limited.steps), 400)
        loud = run_trace("Python", 'print("x" * 20000)', "")
        self.assertTrue(loud.limited)
        self.assertLessEqual(len(loud.output), 16000)
        source = 'class Loud:\n    def __repr__(self):\n        print("BAD")\n        return "bad"\nobj=Loud()\nprint("ok")'
        self.assertEqual(run_trace("Python", source, "").output, "ok\n")
        self.assertEqual(run_trace("Python", "word=input()\nprint(word)", "🌍").output, "🌍\n")

    def test_validation_and_missing_debugger(self):
        self.assertTrue(run_trace("Python", "", "").error)
        self.assertTrue(run_trace("Python", "x" * 60001, "").error)
        self.assertTrue(run_trace("Python", "pass", "x" * 16001).error)
        with patch("dry_run.shutil.which", return_value=None):
            self.assertIn("GDB", run_trace("C", "int main(void) { return 0; }", "").error)

    @unittest.skipUnless(shutil.which("javac") and shutil.which("java"), "JDK unavailable")
    def test_java_variables_input_and_functions(self):
        source = 'import java.util.Scanner;\npublic class Main {\n static int twice(int x) {\n return x * 2;\n }\n public static void main(String[] args) {\n int n = new Scanner(System.in).nextInt();\n int total = 0;\n for (int i=0; i<n; i++) {\n total += twice(i);\n }\n System.out.println(total);\n }\n}'
        result = run_trace("Java", source, "4")
        self.assertEqual(result.error, "")
        self.assertEqual(result.output.strip(), "12")
        self.assertTrue(any(step["function"] == "twice" for step in result.steps))
        self.assertTrue(any(step["locals"].get("total", {}).get("value") == "12" for step in result.steps))
        self.assertTrue(run_trace("Java", "public class Main { invalid }", "").error)
        failed = run_trace("Java", "public class Main {\n public static void main(String[] args) {\n int zero=0;\n System.out.println(1/zero);\n }\n}", "")
        self.assertIn("ArithmeticException", failed.error)
        self.assertTrue(failed.steps)

    @unittest.skipUnless((shutil.which("gcc") or shutil.which("clang")) and shutil.which("gdb"), "C compiler/GDB unavailable")
    def test_c_variables_input_and_functions(self):
        source = '#include <stdio.h>\nint twice(int x) {\n return x * 2;\n}\nint main(void) {\n int n;\n scanf("%d", &n);\n int total=0;\n for(int i=0;i<n;i++) {\n total+=twice(i);\n }\n printf("%d\\n",total);\n return 0;\n}'
        result = run_trace("C", source, "4")
        self.assertEqual(result.error, "")
        self.assertEqual(result.output.strip(), "12")
        self.assertTrue(any(step["function"] == "twice" for step in result.steps))
        self.assertTrue(any(step["locals"].get("total", {}).get("value") == "12" for step in result.steps))
        bad = run_trace("C", "int main(void) { invalid }", "")
        self.assertTrue(bad.error)
        limited = run_trace("C", "int main(void) {\n int i=0;\n while(1) {\n i++;\n }\n}", "")
        self.assertTrue(limited.limited)
        self.assertLessEqual(len(limited.steps), 400)


class PlaybackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_navigation_and_line_highlight(self):
        window = CodePracticeWindow()
        dialog = DryRunDialog(window, "Python", "x=1\nx+=1\nprint(x)")
        result = run_trace("Python", dialog.source, "")
        dialog.load_trace(result)
        self.assertFalse(dialog.previous.isEnabled())
        self.assertTrue(dialog.next.isEnabled())
        dialog.next.click()
        self.assertEqual(dialog.variables.item(0, 0).text(), "x")
        self.assertEqual(dialog.variables.item(0, 2).text(), "1")
        self.assertEqual(dialog.code.textCursor().blockNumber(), 1)
        self.assertTrue(dialog.code.extraSelections())
        dialog.last.click()
        self.assertEqual(dialog.output.toPlainText(), "2\n")
        self.assertFalse(dialog.next.isEnabled())
        dialog.first.click()
        self.assertEqual(dialog.index, 0)
        dialog.close()
        window.close()

    def test_practice_exposes_only_visible_samples(self):
        window = CodePracticeWindow()
        question = parse_package(EXAMPLE)
        question["id"] = "trace-test"
        window.current_question = question
        window.language_combo.addItem("Python")
        window.editor.setPlainText("print(0)")
        with patch("desktop_app.DryRunDialog") as dialog:
            dialog.return_value.worker = None
            window.show_dry_run(False)
        self.assertEqual(dialog.call_args.args[4], question["samples"])
        self.assertNotEqual(dialog.call_args.args[4], question["hidden_tests"])
        window.close()


if __name__ == "__main__":
    unittest.main()
