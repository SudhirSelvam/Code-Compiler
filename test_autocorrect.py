"""Offline correction rules and the preview/apply/undo workflow."""

import os
import shutil
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QDialog, QPlainTextEdit
from autocorrect import suggest_corrections
from code_runner import run_cases
from desktop_app import CodePracticeWindow


class CorrectionTests(unittest.TestCase):
    def test_user_example_and_undefined_name_is_not_invented(self):
        source = 'public class Main {\n public static void main(String[] args) {\n System.out.prinltn("Hello, world!");\n for(iny i=0;i<n; i++){\n }\n }\n}\n'
        corrected, notes = suggest_corrections('Java', source)
        self.assertIn('System.out.println(', corrected)
        self.assertIn('for(int i=0;i<n;', corrected)
        self.assertNotIn('int n', corrected)
        self.assertEqual(len(notes), 2)
        if shutil.which('javac'):
            result = run_cases('Java', corrected, [], compile_only=True)[0]
            self.assertFalse(result.passed)
            self.assertIn('variable n', result.error)
            valid = corrected.replace('for(int', 'int n=3;\n for(int')
            self.assertTrue(run_cases('Java', valid, [], compile_only=True)[0].passed)

    def test_general_name_matching_and_ambiguous_names(self):
        cases = [
            ('Python', 'total = 2\nprint(totla)\n', 'total = 2\nprint(total)\n'),
            ('Python', 'items=[]\nitems.apend(1)\n', 'items=[]\nitems.append(1)\n'),
            ('Python', 'def greet(person):\n    return persno\n', 'def greet(person):\n    return person\n'),
            ('Java', 'int total=2;\nSystem.out.println(totla);\n', 'int total=2;\nSystem.out.println(total);\n'),
            ('Java', 'System.out.println(Integre.parseInt("2"));\n', 'System.out.println(Integer.parseInt("2"));\n'),
            ('C', 'int total=2;\nprintf("%d",totla);\n', 'int total=2;\nprintf("%d",total);\n'),
            ('C', 'innt value = 2;\n', 'int value = 2;\n'),
        ]
        for language, source, expected in cases:
            with self.subTest(language=language, source=source):
                self.assertEqual(suggest_corrections(language, source)[0], expected)
        ambiguous = 'food=1\nfoot=2\nprint(foof)\n'
        self.assertEqual(suggest_corrections('Python', ambiguous)[0], ambiguous)
        self.assertEqual(suggest_corrections('Python', 'print(unknown_name)\n')[0], 'print(unknown_name)\n')
        self.assertEqual(suggest_corrections('Python', 'for inx in range(2)\n    print(inx)\n')[0],
                         'for inx in range(2):\n    print(inx)\n')

    def test_missing_and_mismatched_delimiters(self):
        for source, expected in [
            ('print("hello"\n', 'print("hello")\n'),
            ('print("hello"]\n', 'print("hello")\n'),
            ('data = [1, 2\nprint(data)\n', 'data = [1, 2]\nprint(data)\n'),
            ('values = [\n 1,\n 2\n]\n', 'values = [\n 1,\n 2\n]\n'),
        ]:
            self.assertEqual(suggest_corrections('Python', source)[0], expected)
            compile(expected, 'test', 'exec')
        java = 'public class Main {\n public static void main(String[] args) {\n System.out.println("hi";\n for(int i=0;i<2;i++{\n System.out.println(i];\n }\n'
        corrected, _ = suggest_corrections('Java', java)
        self.assertIn('println("hi");', corrected)
        self.assertIn('i++){', corrected)
        self.assertIn('println(i);', corrected)
        if shutil.which('javac'):
            result = run_cases('Java', corrected, [], compile_only=True)[0]
            self.assertTrue(result.passed, result.error)
        for language, source in [('Java', 'class Main {\n String s="unfinished\n'),
                                 ('C', 'int main(void) {\n /* unfinished')]:
            self.assertEqual(suggest_corrections(language, source)[0], source)

    def test_python_typos_and_parser_identified_colons(self):
        source = 'for i in rnage(3) # prnit\n    prnit("prnit # unchanged", i)\n'
        corrected, notes = suggest_corrections("Python", source)
        self.assertEqual(corrected, 'for i in range(3): # prnit\n    print("prnit # unchanged", i)\n')
        compile(corrected, "test", "exec")
        self.assertEqual(len(notes), 3)
        self.assertEqual(suggest_corrections("Python", 'if True\n    if False\n        pass\n')[0],
                         'if True:\n    if False:\n        pass\n')

    def test_strings_comments_and_declared_names_unchanged(self):
        for language, source in [
            ("Python", 'prnit = 3\nprint(prnit)\n# retrun\ntext="""prnit\nretrun"""\n'),
            ("Python", 'text = "prnit unfinished string\n'),
            ("Java", 'int pritnln = 2;\n// publci\nString text = "publci";\n/* staitc */\n'),
            ("C", '#define prinft(x) \\\n printf(x)\nint prinft = 3;\n/* retrun */\nchar *s="prinft";\n')]:
            self.assertEqual(suggest_corrections(language, source)[0], source)

    def test_java_and_c_simple_statements(self):
        java = 'publci class Main {\n public staitc void main(String[] args) {\n System.out.pritnln("hello") // test\n }\n}\n'
        expected = 'public class Main {\n public static void main(String[] args) {\n System.out.println("hello"); // test\n }\n}\n'
        self.assertEqual(suggest_corrections("Java", java)[0], expected)
        if shutil.which('javac'):
            self.assertTrue(run_cases('Java', expected, [], compile_only=True)[0].passed)
        c = '#include <stdio.h>\nint main(void) {\n int n = 1\n prinft("%d", n)\n retrun 0\n}\n'
        self.assertEqual(suggest_corrections("C", c)[0],
                         '#include <stdio.h>\nint main(void) {\n int n = 1;\n printf("%d", n);\n return 0;\n}\n')
        self.assertEqual(suggest_corrections("Java", 'return "hello" // comment\n')[0],
                         'return "hello"; // comment\n')
        self.assertEqual(suggest_corrections("Java", 'String msg = "hello" // comment\n')[0],
                         'String msg = "hello"; // comment\n')

    def test_ambiguous_syntax_and_valid_code_left_alone(self):
        for source in ['if (x)\n foo();\n', 'void foo()\n{\n}\n',
                       'return x +\n y;\n', 'int x = 3;\n', 'foo(\n 1);\n']:
            self.assertEqual(suggest_corrections("C", source)[0], source)
        for source in ['', 'x'*60001]:
            with self.assertRaises(ValueError):
                suggest_corrections("Python", source)
        with self.assertRaises(ValueError):
            suggest_corrections("Ruby", 'puts 1')


class PreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = CodePracticeWindow()
        self.source = 'prnit("🌍")\n'
        self.window.playground_editor.setPlainText(self.source)

    def tearDown(self):
        if self.window.playground_worker:
            self.window.playground_worker.wait(20000)
            self.app.processEvents()
        self.window.close()

    def test_preview_cancel_apply_undo_and_saved_state(self):
        window = self.window
        saved = dict(window._playground_saved)
        def cancel(dialog):
            preview = dialog.findChild(QPlainTextEdit).toPlainText()
            self.assertIn('Original', preview)
            self.assertIn('Suggested', preview)
            return QDialog.DialogCode.Rejected
        with patch.object(QDialog, 'exec', cancel):
            window.autocorrect_playground()
        self.assertEqual(window.playground_editor.toPlainText(), self.source)
        with patch.object(QDialog, 'exec', return_value=QDialog.DialogCode.Accepted):
            window.autocorrect_playground()
        self.assertEqual(window.playground_editor.toPlainText(), 'print("🌍")\n')
        self.assertEqual(window._playground_saved, saved)
        window.playground_editor.undo()
        self.assertEqual(window.playground_editor.toPlainText(), self.source)
        window.playground_editor.redo()
        self.assertEqual(window.playground_editor.toPlainText(), 'print("🌍")\n')

    def test_stale_preview_and_running_worker(self):
        window = self.window
        def changed(dialog):
            window.playground_editor.setPlainText('print("new")')
            return QDialog.DialogCode.Accepted
        with patch.object(QDialog, 'exec', changed):
            window.autocorrect_playground()
        self.assertEqual(window.playground_editor.toPlainText(), 'print("new")')
        with patch.object(window, 'playground_worker') as worker, patch.object(QDialog, 'exec') as preview:
            worker.isRunning.return_value = True
            window.autocorrect_playground()
            preview.assert_not_called()

    def test_apply_checks_remaining_errors_without_running(self):
        window = self.window
        window.playground_language.setCurrentText('Java')
        window.playground_editor.setPlainText('public class Main {\n public static void main(String[] args) {\n System.out.prinltn(n);\n }\n}')
        with patch.object(QDialog, 'exec', return_value=QDialog.DialogCode.Accepted), patch.object(window, 'start_playground') as check:
            window.autocorrect_playground()
            check.assert_called_once_with(True)
        self.assertIn('System.out.println(n)', window.playground_editor.toPlainText())
        self.assertNotIn('int n', window.playground_editor.toPlainText())


if __name__ == '__main__':
    unittest.main()
