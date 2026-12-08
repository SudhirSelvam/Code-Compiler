"""Build a single Windows installer from a PyInstaller application folder."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parent


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-dir", type=Path, default=ROOT / "dist" / "CodePracticeStudio")
    args = parser.parse_args()
    app_dir = args.app_dir.resolve()
    for name in ("CodePracticeStudio.exe", "python_exec_runner.exe", "_internal/assets/app.ico"):
        if not (app_dir / name).is_file():
            parser.error(f"Missing {app_dir / name}. Build the portable app first.")

    candidates = [
        ROOT / "build/tools/nsis-3.13/makensis.exe",
        Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "NSIS/makensis.exe",
        Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "NSIS/makensis.exe",
    ]
    compiler = shutil.which("makensis") or next((str(path) for path in candidates if path.is_file()), None)
    if not compiler:
        parser.error("NSIS compiler not found. Install NSIS 3, or extract nsis-3.13.zip into build/tools.")

    files = sorted(path for path in app_dir.rglob("*") if path.is_file())
    if any(path.is_symlink() or not path.resolve().is_relative_to(app_dir) for path in files):
        parser.error("Application files must stay inside the application folder.")
    directories = {parent for path in files for parent in path.relative_to(app_dir).parents if parent != Path(".")}

    def nsis_path(path: Path) -> str:
        return str(path).replace("$", "$$").replace('"', '$\\"')

    commands = [f'Delete "$INSTDIR\\{nsis_path(path.relative_to(app_dir))}"' for path in files]
    commands += [f'RMDir "$INSTDIR\\{nsis_path(path)}"' for path in sorted(directories, key=lambda path: (-len(path.parts), str(path)))]
    manifest = ROOT / "build/installer-uninstall.nsh"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text("\n".join(commands) + "\n", encoding="utf-8")
    output = ROOT / "dist/installer"
    output.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        compiler, "/V2", "/WX", f"/DAPP_DIR={app_dir}", f"/DUNINSTALL_LIST={manifest}",
        f"/DAPP_SIZE_KB={sum(path.stat().st_size for path in files) // 1024}",
        str(ROOT / "CodePracticeStudio.nsi"),
    ], cwd=ROOT, check=True)
    installer = output / "CodePracticeStudio-Setup-1.0.0.exe"
    if not installer.is_file() or installer.stat().st_size < 100_000:
        raise RuntimeError("Installer output is missing or incomplete.")
    print(f"Setup ready: {installer} ({installer.stat().st_size / 1024 / 1024:.1f} MB)")


if __name__ == "__main__":
    main()
