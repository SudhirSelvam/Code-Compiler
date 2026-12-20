<img src="assets/app.svg" alt="CodePractice Studio icon" width="72">

# CodePractice Studio

A native Windows desktop application for practicing **Python, Java, and C**. Import programming questions, solve them against sample and hidden tests, or use the standalone playground to open, edit, check, run, and save programs.

Built with Python and PySide6. Practice runs locally without a browser, web server, or paid API key. Internet is needed for initial dependency installation; preparing a new question with an external AI service is optional.

## Easy installation (Windows)

**[Download CodePracticeStudio-Setup-1.2.0.exe](https://github.com/SudhirSelvam/Code-Compiler/raw/refs/heads/main/installer/CodePracticeStudio-Setup-1.2.0.exe)** — one setup file, approximately 39 MB, including offline autocorrect, dry runs, and editor shortcuts.

1. Download the setup file using the link above. It is also available in the [installer folder](installer); open the file there and select the download button.
2. Double-click the downloaded file and follow the installer. You can choose the installation folder and an optional desktop shortcut.
3. Open **CodePractice Studio** from the Start menu or desktop shortcut.

To update an existing installation, save any open code, close the app, and run the new setup using the same installation folder. Saved questions and progress stay in `%LOCALAPPDATA%\CodePracticeStudio`. The repository's `installer` folder contains the current setup; older setup files and duplicate portable builds are not needed to use the updated app.

Requires **64-bit Windows 10 or later**. **Python is included**: you do not need to install Python, download the source, or copy `_internal` separately. Java requires a JDK (11 or newer for dry runs); C requires GCC/Clang, plus GDB for dry runs. Add these tools to `PATH`, restart the app, and check **Settings** after installation.

The app installs for your Windows account without requiring administrator access. Uninstall it from Windows **Settings → Apps**. Saved questions and progress stay in `%LOCALAPPDATA%\CodePracticeStudio` when you uninstall. This release's setup executable is unsigned.

## Features

Version **1.2.0** adds [offline autocorrect](#autocorrect-in-the-playground) with a review preview, one-step Undo, and automatic compilation checks. It also includes [step-by-step dry runs](#step-through-a-dry-run) for Python, Java, and C and [editor shortcuts](#editor-shortcuts), including **Ctrl+Alt+Up/Down** to add cursors.

- **Practice workspace:** resizable description, code, and result panels in a black and charcoal theme.
- **Code editor:** line numbers, language-aware syntax colors, automatic bracket and quote pairing, selection wrapping, indentation, and Tab/Shift+Tab support.
- **Test results:** green correct and red wrong cases, selection of the first failure, and input/output comparisons for visible samples. Hidden test contents stay private in the results screen.
- **Error feedback:** wrong answers, execution errors, and time limit failures.
- **Question import:** copy the included prompt, paste a tagged response, preview it, and save it. A working example is included.
- **Code playground:** custom standard input, compile-only checks, standalone runs, and opening/saving UTF-8 `.py`, `.java`, and `.c` files. Opening asks before replacing unsaved code for that language.
- **Progress:** locally saved submission summaries and a table that fills the available width.
- **Application icon:** a custom code-bracket icon for the header, window, taskbar, and Windows executable.
- **Dry run:** Python, Java, and C execution snapshots with line highlighting, local variable values, output, and forward/backward navigation. Practice uses visible samples or custom input; hidden inputs are never exposed.
- **Keyboard shortcuts:** Ctrl+Alt+Up/Down multi-cursor editing, line moves/duplicates, comments, find/replace, file open/save, and grouped Undo/Redo. Press **F1** or the keyboard button to see all supported shortcuts.
- **Offline autocorrect:** preview suggestions for misspelled keywords, common functions, names declared in your program, and simple punctuation mistakes. Applying checks compilation without executing the program, and all edits can be undone together. Included in setup 1.2.0.

## Requirements

To run or build from source, use **Windows with Python 3.10 or later**. Dependencies are listed in [requirements.txt](requirements.txt).

| Language | Running from source | Packaged app |
| --- | --- | --- |
| Python | Project's Python environment | Bundled runner; no Python installation required |
| Java | JDK with `java` and `javac` on `PATH` | Same JDK requirement |
| C | GCC or Clang on `PATH` | Same compiler requirement |

The **Settings** screen reports which language tools are available.

## Run from source

```powershell
git clone https://github.com/SudhirSelvam/Code-Compiler.git
cd Code-Compiler
```

Double-click **Start_CodePractice.bat**. It creates a virtual environment and installs dependencies before opening the app. Alternatively, run these commands in PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe desktop_app.py
```

## Build and share the Windows application

Close any running copy of the build you are replacing, then double-click **Build_Windows_Offline.bat**. The first build needs internet to install dependencies. The script builds the desktop app, embeds its icon, and bundles a separate Python runner.

```text
dist/CodePracticeStudio/
├── CodePracticeStudio.exe
├── python_exec_runner.exe
└── _internal/
```

**Share the entire `dist/CodePracticeStudio` folder**, preferably as a ZIP. The recipient extracts it and starts `CodePracticeStudio.exe`. Keep both executables and everything inside `_internal` together. A build with a versioned name, such as `CodePracticeStudio-Latest`, follows the same rule.

The packaged UI and Python runner work offline. Java and C need their compilers installed separately. The bundled Python runner includes common modules such as `math`, `collections`, `heapq`, `itertools`, `json`, and `statistics`; third-party packages are not included. For another standard-library module, add an explicit import to `python_exec_runner.py` and rebuild, or run from source with your own Python environment.

Temporary build output in `dist` and `build`, virtual environments, and personal questions/progress are excluded from Git commits. The tested single-file setup is included in [installer](installer) for easy installation. Use the build steps above if you want to create your own build.

### Create a single setup file

After building the portable app, install [NSIS 3](https://nsis.sourceforge.io/Download), or extract the portable `nsis-3.13.zip` distribution into `build/tools` so it contains `build/tools/nsis-3.13/makensis.exe`. Then run:

```powershell
.\.venv\Scripts\python.exe build_setup.py
```

This creates **`dist/installer/CodePracticeStudio-Setup-1.2.0.exe`**. Share just this setup executable; recipients do not need to copy `_internal` or the Python runner separately.

Setup installs for the current user under `%LOCALAPPDATA%\Programs\CodePracticeStudio`, creates a Start menu shortcut, offers an optional desktop shortcut, and registers an uninstaller in Windows Settings. It includes Python; Java and C still need their own compiler installations, and C dry runs also need GDB. Uninstall removes the packaged application files and keeps saved questions, progress, and user-created files. The setup is unsigned.

The installer definition is in `CodePracticeStudio.nsi`; `build_setup.py` validates the portable folder and generates a file-specific uninstall list. Run its checks with `.\.venv\Scripts\python.exe -m unittest -v test_build_setup`.

## Add and solve a question

1. Open **Add a question** and select **Load example**, or copy the prompt and ask an AI assistant to produce a question package.
2. Paste the complete tagged package into the question box.
3. Select **Parse question package**, review the preview, and select **Save question**.
4. Open **Practice**, choose a question and language, and edit the starter program.
5. Select **Run samples** to inspect visible cases, or **Submit solution** to check hidden cases and record progress.

See [examples/sum_two_numbers.txt](examples/sum_two_numbers.txt) for the package format. It uses tags including `[TITLE]`, `[PROBLEM]`, `[SAMPLE_TESTS]`, `[HIDDEN_TESTS]`, and language-specific starter-code sections. Each test contains `[TEST]`, `Input:`, `Output:`, and `[/TEST]`.

Programs must read standard input and print standard output. **Java must use `public class Main`.** In the playground, **Compile / Check** checks Python syntax or compiles Java/C without executing. **Run code** compiles if needed and shows output without judging it against a question.

## Step through a dry run

1. Choose a language and write a complete program in **Practice** or **Code playground**.
2. Select **Dry run**, choose a visible sample or enter custom input, then select **Start dry run**.
3. Use **Next**, **Previous**, **Restart**, and **Last step** to inspect the recorded execution. Gold values have changed from the preceding snapshot. The highlighted line has not executed yet; the final screen shows the last captured locals and final output.

| Language | Dry-run requirements |
| --- | --- |
| Python | Included with the packaged application |
| Java | JDK 11 or newer, with `java` and `javac` on `PATH` |
| C | GCC/Clang and **GDB** on `PATH`; restart the app after installing them |

Dry run **executes your code once** and replays up to 400 snapshots; file and network actions still occur. Use trusted local code. Values belong to the current function, and large collections are abbreviated. C values before initialization are undefined, C values use the debugger's textual format, and C output appears on the final step.

## Autocorrect in the playground

1. Open **Code playground**, select Python, Java, or C, and enter your program.
2. Select **Autocorrect…** to review a list of proposed edits and an original/suggested diff.
3. Select **Apply corrections**, or **Cancel** to keep your code. **Ctrl+Z** undoes all applied corrections together.
4. Applying automatically checks Python syntax or compiles Java/C without running your program. Check the output for any remaining errors, then use **Save code…** to save it. If no corrections are suggested, Autocorrect still checks compilation.

Autocorrect works offline without an API key and does not execute or save your program. It suggests unambiguous near matches for language keywords, common library names, and detected declarations in your file. Matching handles a missing/extra letter, a substituted letter, an adjacent letter swap, or incorrect capitalization; some additional common typos have explicit rules. For example, Java `prinltn` becomes `println`, `iny i=0` becomes `int i=0`, and `totla` can become a declared `total`.

Syntax suggestions include Python colons and missing closing delimiters identified by its parser, simple Java/C semicolons, mismatched parentheses/square brackets, missing parentheses before statement terminators or control blocks, and missing final braces. Strings, comments, C preprocessor directives, and detected declarations are protected. Ambiguous name matches are left alone.

This is a rule-based suggestion tool, not an AI repair service or a full language server. Matching is not scope-aware and does not know every external API; a suggestion can change meaning. It cannot fix every syntax or logic error, infer missing declarations, or choose values for undefined variables. In `for (iny i=0; i<n; i++)`, it can fix `iny`, but you must declare `n` with your intended value. Java's compile check reports that remaining error. A successful compile check does not guarantee correct behavior. Always review the preview.

## Editor shortcuts

| Keys | Action |
| --- | --- |
| Ctrl+Alt+Up / Down | Add a cursor above / below; edits and clipboard operations apply to the cursors |
| Escape | Clear extra cursors |
| Alt+Up / Down | Move current or selected lines |
| Shift+Alt+Up / Down | Duplicate current or selected lines |
| Ctrl+/ | Comment / uncomment |
| Tab / Shift+Tab | Indent / unindent |
| Ctrl+F; F3 / Shift+F3 | Find; next / previous match |
| Ctrl+H | Replace all occurrences as one undoable action |
| Ctrl+S / Ctrl+O | Save code / open source in the playground |
| Ctrl+C / X / V | Copy / cut / paste |
| Ctrl+Z; Ctrl+Y or Ctrl+Shift+Z | Undo / redo |
| Ctrl+A | Select all |
| Ctrl+Left / Right; Ctrl+Home / End | Move by word; start / end of file (Shift extends selection) |
| F1 | Shortcut guide |

## Local data and backups

| Mode | Questions and submission summaries |
| --- | --- |
| Source | `data/questions.json` and `data/attempts.json` in the project folder |
| Packaged Windows app | `%LOCALAPPDATA%\CodePracticeStudio\questions.json` and `attempts.json` |

The app creates these files when needed. They are not included in this repository or in a shared application folder. To transfer your library or progress, close the app on both computers, back up existing destination files, and copy the relevant JSON files to the destination's data folder.

Editor drafts are kept in memory during the session. Use **Save code…** in the playground to keep source code on disk; submission history stores result summaries, not your code.

## Run the checks

```powershell
.\.venv\Scripts\python.exe -m unittest -v test_app test_build_setup test_dry_run test_editor_shortcuts test_autocorrect
```

Checks use temporary storage and do not change your personal library. They cover question import and validation, editor drafts and keyboard behavior, syntax colors, opening/saving code, compile-only checks, sample/hidden results, timeouts, progress-table resizing, dry-run playback and limits, and multi-cursor editing with grouped undo/redo. Java execution is checked when a JDK is available; C dry runs are checked when a compiler and GDB are available. The bundled Python runner is checked when a packaged build exists in `dist`.

## Execution limits

This is a local, single-user learning app. Programs run on your computer in temporary folders with time limits, but **the runner is not a security sandbox**. Run code you trust. Do not expose the runner as a public service; multi-user execution requires stronger isolation and resource controls.

Syntax highlighting uses lexical rules and naming patterns rather than a language server. It does not provide compiler-level symbol analysis or full code completion.

## Project files

```text
Code-Compiler/
├── desktop_app.py              # Desktop screens, editor, worker threads
├── code_runner.py              # Python, Java, and C execution/checks
├── autocorrect.py              # Offline typo and simple syntax suggestions
├── dry_run.py                  # Bounded execution tracing
├── runners/TraceRunner.java    # JDK debugger helper for Java dry runs
├── python_exec_runner.py       # Python runner packaged with the app
├── question_format.py          # Question prompt, parser, validation
├── storage.py                  # Local question and attempt storage
├── test_app.py                 # Automated checks
├── test_dry_run.py             # Tracing, playback, and visible-sample privacy checks
├── test_editor_shortcuts.py    # Multi-cursor editing and shortcut checks
├── test_autocorrect.py         # Correction rules, preview, and undo checks
├── build_setup.py              # Build the single setup executable
├── CodePracticeStudio.nsi      # Installer and uninstaller definition
├── test_build_setup.py         # Installer build checks
├── installer/                  # Ready-to-install Windows setup executable
├── assets/                     # Editable SVG and Windows icon
├── examples/                   # Example question package
├── requirements.txt
├── Start_CodePractice.bat      # Launch from source
└── Build_Windows_Offline.bat   # Build the portable Windows app
```
