"""Check installer inputs and its file-specific uninstall manifest without installing."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import build_setup


class SetupBuildTests(unittest.TestCase):
    def test_build_tracks_only_packaged_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            app = root / "portable"
            for name in ("CodePracticeStudio.exe", "python_exec_runner.exe", "_internal/assets/app.ico", "_internal/library.dll"):
                path = app / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"test")

            def compile_setup(*args, **kwargs):
                output = root / "dist/installer/CodePracticeStudio-Setup-1.0.0.exe"
                output.write_bytes(b"MZ" + bytes(100_000))

            with patch.object(build_setup, "ROOT", root), patch("sys.argv", ["build_setup.py", "--app-dir", str(app)]), patch.object(build_setup.shutil, "which", return_value="makensis.exe"), patch.object(build_setup.subprocess, "run", side_effect=compile_setup) as compiler:
                build_setup.main()
            manifest = (root / "build/installer-uninstall.nsh").read_text(encoding="utf-8")
            self.assertIn('Delete "$INSTDIR\\CodePracticeStudio.exe"', manifest)
            self.assertIn('Delete "$INSTDIR\\_internal\\library.dll"', manifest)
            self.assertIn('RMDir "$INSTDIR\\_internal\\assets"', manifest)
            self.assertNotIn("/r", manifest.lower())
            self.assertNotIn("AppData", manifest)
            self.assertIn("/WX", compiler.call_args.args[0])

    def test_missing_build_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch("sys.argv", ["build_setup.py", "--app-dir", temp]), patch.object(build_setup.subprocess, "run") as compiler, patch("sys.stderr"):
                with self.assertRaises(SystemExit):
                    build_setup.main()
                compiler.assert_not_called()


if __name__ == "__main__":
    unittest.main()
