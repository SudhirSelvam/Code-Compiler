from __future__ import annotations

import sys
import re
from difflib import unified_diff
from html import escape
from pathlib import Path

from PySide6.QtCore import QEvent, QIODevice, QRect, QSaveFile, Qt, QThread, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QSyntaxHighlighter, QTextCharFormat, QTextCursor, QTextFormat, QTextDocument
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QTabBar,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from code_runner import CaseResult, run_cases, tool_status
from autocorrect import LANGUAGE_KEYWORDS, suggest_corrections
from dry_run import TraceResult, run_trace
from question_format import PackageFormatError, format_prompt, parse_package
from storage import delete_question, list_attempts, list_questions, save_attempt, save_question


APP_DIR = Path(__file__).resolve().parent


def resource_path(relative: str) -> Path:
    bundle_dir = Path(getattr(sys, "_MEIPASS", APP_DIR))
    return bundle_dir / relative


class LineNumberArea(QWidget):
    def paintEvent(self, event) -> None:
        editor = self.parentWidget()
        painter = QPainter(self)
        painter.fillRect(event.rect(), QColor("#1e1e1e"))
        painter.setFont(editor.font())
        block = editor.firstVisibleBlock()
        current = editor.textCursor().blockNumber()
        while block.isValid():
            top = editor.blockBoundingGeometry(block).translated(editor.contentOffset()).top()
            height = editor.blockBoundingRect(block).height()
            if top > event.rect().bottom():
                break
            if block.isVisible() and top + height >= event.rect().top():
                painter.setPen(QColor("#6ee7d0" if block.blockNumber() == current else "#929292"))
                painter.drawText(0, round(top), self.width() - 8, editor.fontMetrics().height(),
                                 Qt.AlignmentFlag.AlignRight, str(block.blockNumber() + 1))
            block = block.next()


class CodeEditor(QPlainTextEdit):
    pairs = {"(": ")", "[": "]", "{": "}", '"': '"', "'": "'"}
    save_requested = Signal()
    open_requested = Signal()

    def __init__(self):
        super().__init__()
        self._extra_cursors = []
        self._search_text = ""
        self.line_numbers = LineNumberArea(self)
        self.line_numbers.setAccessibleName("Line numbers")
        self.blockCountChanged.connect(self.update_line_number_width)
        self.updateRequest.connect(self.update_line_numbers)
        self.cursorPositionChanged.connect(self.line_numbers.update)
        self.update_line_number_width()

    def clear_extra_cursors(self) -> None:
        if self._extra_cursors:
            self._extra_cursors = []
            self.setExtraSelections([])
            self.viewport().update()

    def setPlainText(self, text: str) -> None:
        if hasattr(self, "_extra_cursors"):
            self.clear_extra_cursors()
        super().setPlainText(text)

    def clear(self) -> None:
        self.clear_extra_cursors()
        super().clear()

    def mousePressEvent(self, event) -> None:
        self.clear_extra_cursors()
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._extra_cursors:
            painter = QPainter(self.viewport())
            painter.setPen(QColor("#6ee7d0"))
            for cursor in self._extra_cursors:
                rect = self.cursorRect(cursor)
                painter.drawLine(rect.topLeft(), rect.bottomLeft())

    def mark_cursors(self) -> None:
        # Merge overlapping selections before they can edit the same text twice.
        groups = []
        cursors = [(True, QTextCursor(self.textCursor()))] + [(False, QTextCursor(c)) for c in self._extra_cursors]
        for primary, cursor in sorted(cursors, key=lambda item: item[1].selectionStart()):
            start, end = cursor.selectionStart(), cursor.selectionEnd()
            if groups and start <= groups[-1][1].selectionEnd():
                old_primary, old = groups[-1]
                merged = QTextCursor(self.document())
                merged.setPosition(old.selectionStart())
                merged.setPosition(max(end, old.selectionEnd()), QTextCursor.MoveMode.KeepAnchor)
                groups[-1] = (primary or old_primary, merged)
            else:
                groups.append((primary, cursor))
        self.setTextCursor(next(cursor for primary, cursor in groups if primary))
        self._extra_cursors = [cursor for primary, cursor in groups if not primary]
        selections = []
        for cursor in self._extra_cursors:
            selection = QTextEdit.ExtraSelection()
            selection.cursor = cursor
            selection.format.setBackground(QColor("#35536d"))
            selections.append(selection)
        self.setExtraSelections(selections)
        self.viewport().update()

    def add_vertical_cursor(self, direction) -> None:
        cursors = [self.textCursor(), *self._extra_cursors]
        edge = min if direction == QTextCursor.MoveOperation.Up else max
        cursor = QTextCursor(edge(cursors, key=lambda item: item.position()))
        cursor.clearSelection()
        if cursor.movePosition(direction):
            self._extra_cursors.append(cursor)
            self.mark_cursors()

    def move_lines(self, down: bool, duplicate: bool) -> None:
        self.clear_extra_cursors()
        cursor = self.textCursor()
        selected = cursor.hasSelection()
        column = cursor.positionInBlock()
        first = self.document().findBlock(cursor.selectionStart())
        last = self.document().findBlock(max(cursor.selectionStart(), cursor.selectionEnd() - 1))
        start, end = first.position(), last.position() + last.length() - 1
        edit = QTextCursor(self.document())
        edit.setPosition(start)
        edit.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        text = edit.selectedText().replace("\u2029", "\n")
        size = end - start
        edit.beginEditBlock()
        if duplicate:
            edit.setPosition(end if down else start)
            edit.insertText("\n" + text if down else text + "\n")
            new_start = end + 1 if down else start
        else:
            neighbor = last.next() if down else first.previous()
            if not neighbor.isValid():
                edit.endEditBlock()
                return
            if down:
                edit.setPosition(start)
                edit.setPosition(neighbor.position() + neighbor.length() - 1, QTextCursor.MoveMode.KeepAnchor)
                new_start = start + neighbor.length()
                edit.insertText(neighbor.text() + "\n" + text)
            else:
                edit.setPosition(neighbor.position())
                edit.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
                new_start = neighbor.position()
                edit.insertText(text + "\n" + neighbor.text())
        edit.endEditBlock()
        cursor.setPosition(new_start)
        if selected:
            cursor.setPosition(new_start + size, QTextCursor.MoveMode.KeepAnchor)
        else:
            cursor.setPosition(new_start + min(column, cursor.block().length() - 1))
        self.setTextCursor(cursor)

    def toggle_comment(self) -> None:
        cursor = self.textCursor()
        numbers = set()
        for selection in (cursor, *self._extra_cursors):
            first = self.document().findBlock(selection.selectionStart()).blockNumber()
            last = self.document().findBlock(max(selection.selectionStart(), selection.selectionEnd() - 1)).blockNumber()
            numbers.update(range(first, last + 1))
        blocks = [self.document().findBlockByNumber(i) for i in sorted(numbers)]
        prefix = "#" if self.document().property("language") == "Python" else "//"
        nonempty = [block.text().lstrip() for block in blocks if block.text().strip()]
        uncomment = bool(nonempty) and all(text.startswith(prefix) for text in nonempty)
        cursor.beginEditBlock()
        for block in blocks:
            text = block.text()
            indent = len(text) - len(text.lstrip(" \t"))
            edit = QTextCursor(block)
            edit.setPosition(block.position() + indent)
            if uncomment and text[indent:].startswith(prefix):
                count = len(prefix) + int(text[indent + len(prefix):].startswith(" "))
                edit.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, count)
                edit.removeSelectedText()
            elif not uncomment:
                edit.insertText(prefix + " ")
        cursor.endEditBlock()
        self.setTextCursor(cursor)
        if self._extra_cursors:
            self.mark_cursors()

    def find_next(self, backwards: bool = False) -> None:
        if not self._search_text:
            return
        self.clear_extra_cursors()
        flags = QTextDocument.FindFlag.FindBackward if backwards else QTextDocument.FindFlag(0)
        old = self.textCursor()
        if not self.find(self._search_text, flags):
            self.moveCursor(QTextCursor.MoveOperation.End if backwards else QTextCursor.MoveOperation.Start)
            if not self.find(self._search_text, flags):
                self.setTextCursor(old)
                QApplication.beep()

    def find_text(self, replace: bool = False) -> None:
        text, accepted = QInputDialog.getText(self, "Replace all" if replace else "Find", "Find text:", text=self.textCursor().selectedText() or self._search_text)
        if not accepted or not text:
            return
        self._search_text = text
        if not replace:
            self.find_next()
            return
        replacement, accepted = QInputDialog.getText(self, "Replace all", "Replace with:")
        if not accepted:
            return
        self.clear_extra_cursors()
        transaction = QTextCursor(self.document())
        transaction.beginEditBlock()
        cursor = self.document().find(text, 0)
        count = 0
        while not cursor.isNull():
            cursor.insertText(replacement)
            count += 1
            cursor = self.document().find(text, cursor)
        transaction.endEditBlock()
        QMessageBox.information(self, "Replace all", f"Replaced {count} occurrence(s).")

    def edit_multiple(self, event) -> None:
        self.mark_cursors()
        cursors = [(0, QTextCursor(self.textCursor()))] + [(i + 1, QTextCursor(c)) for i, c in enumerate(self._extra_cursors)]
        control = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier) and not bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
        if control and event.key() in (Qt.Key.Key_C, Qt.Key.Key_X):
            pieces = [c.selectedText().replace("\u2029", "\n") if c.hasSelection() else c.block().text() for _, c in sorted(cursors, key=lambda item: item[1].position())]
            QApplication.clipboard().setText("\n".join(pieces))
            if event.key() == Qt.Key.Key_C:
                return
        pasted = QApplication.clipboard().text().replace("\r\n", "\n") if control and event.key() == Qt.Key.Key_V else ""
        lines = pasted.split("\n")
        paste_values = {index: lines[i] if len(lines) == len(cursors) else pasted for i, (index, _) in enumerate(sorted(cursors, key=lambda item: item[1].position()))}
        transaction = QTextCursor(self.document())
        transaction.beginEditBlock()
        updated = {}
        for index, cursor in sorted(cursors, key=lambda item: item[1].selectionStart(), reverse=True):
            if control and event.key() == Qt.Key.Key_V:
                cursor.insertText(paste_values[index])
            elif control and event.key() == Qt.Key.Key_X:
                if not cursor.hasSelection():
                    block = cursor.block()
                    start, end = block.position(), block.position() + block.length() - 1
                    if block.next().isValid():
                        end += 1
                    elif start:
                        start -= 1
                    cursor.setPosition(start)
                    cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
                cursor.removeSelectedText()
            else:
                self.setTextCursor(cursor)
                self.edit_key(event)
                cursor = QTextCursor(self.textCursor())
            updated[index] = cursor
        transaction.endEditBlock()
        self.setTextCursor(updated[0])
        self._extra_cursors = [updated[i] for i in range(1, len(updated))]
        self.mark_cursors()

    def keyPressEvent(self, event) -> None:
        modifiers = event.modifiers()
        control, alt, shift = (bool(modifiers & flag) for flag in (Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.AltModifier, Qt.KeyboardModifier.ShiftModifier))
        if control and not alt and event.key() in (Qt.Key.Key_F, Qt.Key.Key_H):
            self.find_text(event.key() == Qt.Key.Key_H and not self.isReadOnly())
            return
        if event.key() == Qt.Key.Key_F3:
            self.find_next(shift)
            return
        if self.isReadOnly():
            super().keyPressEvent(event)
            return
        if control and not alt and event.key() in (Qt.Key.Key_S, Qt.Key.Key_O):
            (self.save_requested if event.key() == Qt.Key.Key_S else self.open_requested).emit()
            return
        if control and not alt and event.key() in (Qt.Key.Key_Z, Qt.Key.Key_Y):
            self.clear_extra_cursors()
            self.redo() if event.key() == Qt.Key.Key_Y or shift else self.undo()
            return
        if control and alt and event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self.add_vertical_cursor(QTextCursor.MoveOperation.Up if event.key() == Qt.Key.Key_Up else QTextCursor.MoveOperation.Down)
            return
        if alt and not control and event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self.move_lines(event.key() == Qt.Key.Key_Down, shift)
            return
        if control and not alt and event.key() == Qt.Key.Key_Slash:
            self.toggle_comment()
            return
        if event.key() == Qt.Key.Key_Escape and self._extra_cursors:
            self.clear_extra_cursors()
            return
        if control and not alt and event.key() == Qt.Key.Key_A:
            self.clear_extra_cursors()
        if self._extra_cursors:
            self.edit_multiple(event)
        else:
            self.edit_key(event)

    def edit_key(self, event) -> None:
        # shortcut: character-based pairing; use language tokens for string/comment-aware editing.
        if self.isReadOnly() or event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier):
            super().keyPressEvent(event)
            return
        cursor = self.textCursor()
        position = cursor.position()
        before = self.document().characterAt(position - 1) if position else ""
        after = self.document().characterAt(position)
        prefix_cursor = QTextCursor(cursor)
        prefix_cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock, QTextCursor.MoveMode.KeepAnchor)
        prefix = prefix_cursor.selectedText()
        escaped = (len(prefix) - len(prefix.rstrip("\\"))) % 2 == 1
        text = event.text()
        if event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            backwards = event.key() == Qt.Key.Key_Backtab or bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            if cursor.hasSelection() or backwards:
                first = self.document().findBlock(cursor.selectionStart())
                last = self.document().findBlock(max(cursor.selectionStart(), cursor.selectionEnd() - 1))
                block = first
                cursor.beginEditBlock()
                while block.isValid() and block.blockNumber() <= last.blockNumber():
                    edit = QTextCursor(block)
                    line = block.text()
                    if backwards:
                        count = 1 if line.startswith("\t") else min(4, len(line) - len(line.lstrip(" ")))
                        edit.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, count)
                        edit.removeSelectedText()
                    else:
                        edit.insertText("    ")
                    block = block.next()
                cursor.endEditBlock()
            else:
                cursor.insertText(" " * (4 - cursor.positionInBlock() % 4))
            self.setTextCursor(cursor)
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            indent = re.match(r"[ \t]*", prefix).group()
            opener = prefix.rstrip()[-1:]
            extra = "    " if opener in ("{", "[", "(", ":") else ""
            cursor.beginEditBlock()
            if not cursor.hasSelection() and opener in ("{", "[", "(") and after == self.pairs[opener]:
                cursor.insertText("\n" + indent + extra + "\n" + indent)
                cursor.movePosition(QTextCursor.MoveOperation.PreviousBlock)
                cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
            else:
                cursor.insertText("\n" + indent + extra)
            cursor.endEditBlock()
            self.setTextCursor(cursor)
            return
        if event.key() == Qt.Key.Key_Backspace and not cursor.hasSelection() and before in self.pairs and after == self.pairs[before]:
            cursor.beginEditBlock()
            cursor.deletePreviousChar()
            cursor.deleteChar()
            cursor.endEditBlock()
            self.setTextCursor(cursor)
            return
        if text and text in self.pairs.values() and after == text and not cursor.hasSelection() and not escaped:
            cursor.movePosition(QTextCursor.MoveOperation.Right)
            self.setTextCursor(cursor)
            return
        if text in self.pairs and not (not cursor.hasSelection() and text in ('"', "'") and (escaped or before.isalnum() or before == "_")):
            selected = cursor.selectedText().replace("\u2029", "\n")
            if selected or not after.strip() or after in ")]},;:'\"":
                cursor.beginEditBlock()
                start = cursor.selectionStart()
                cursor.insertText(text + selected + self.pairs[text])
                cursor.movePosition(QTextCursor.MoveOperation.Left)
                if selected:
                    cursor.setPosition(start + 1, QTextCursor.MoveMode.KeepAnchor)
                cursor.endEditBlock()
                self.setTextCursor(cursor)
                return
        super().keyPressEvent(event)

    def update_line_number_width(self, _count: int = 0) -> None:
        width = 12 + self.fontMetrics().horizontalAdvance("9") * len(str(self.blockCount()))
        self.setViewportMargins(width, 0, 0, 0)
        self.position_line_numbers()

    def position_line_numbers(self) -> None:
        viewport = self.viewport().geometry()
        width = self.viewportMargins().left()
        self.line_numbers.setGeometry(QRect(viewport.left() - width, viewport.top(), width, viewport.height()))
        self.line_numbers.update()

    def update_line_numbers(self, rect: QRect, dy: int) -> None:
        if dy:
            self.line_numbers.scroll(0, dy)
        else:
            self.line_numbers.update(0, rect.y(), self.line_numbers.width(), rect.height())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.position_line_numbers()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange) and hasattr(self, "line_numbers"):
            self.update_line_number_width()


class CodeHighlighter(QSyntaxHighlighter):
    # shortcut: types use names and capitalization; use a language server for semantic resolution.
    colors = {"keyword": "#79b8ff", "control": "#c792ea", "type": "#5ed7c0",
              "function": "#f3d98b", "word": "#b5d9f5", "string": "#edb48b",
              "number": "#a7dca5", "comment": "#859d8b", "operator": "#d9a2e8",
              "punctuation": "#dac78f", "directive": "#c792ea"}
    controls = set("if else elif for while do return break continue switch case default try catch except finally throw throws raise yield await async with match".split())
    types = set("void int long short double float char boolean bool byte unsigned signed size_t String Integer Long Double Float Character Boolean Object Scanner System List ArrayList Map HashMap Set HashSet Math str list dict tuple set bytes complex".split())
    language_keywords = LANGUAGE_KEYWORDS
    call = re.compile(r"\s*\(")
    delimiters = {1: "*/", 2: '"""', 3: "'''"}

    def __init__(self, document):
        super().__init__(document)
        self.formats = {}
        for name, color in self.colors.items():
            style = QTextCharFormat()
            style.setForeground(QColor(color))
            self.formats[name] = style
        self.language = ""
        self.set_language("Python")

    def set_language(self, language: str) -> None:
        if language == self.language:
            return
        self.language = language
        self.document().setProperty("language", language)
        comment = r"\#.*" if language == "Python" else r"//.*"
        multiline = re.escape('"""') + "|" + re.escape("'''") if language == "Python" else r"/\*"
        self.tokens = re.compile(
            f"(?P<comment>{comment})|(?P<multiline>{multiline})|"
            r"(?P<string>\"(?:\\.|[^\"\\])*\"?|'(?:\\.|[^'\\])*'?)|"
            r"(?P<directive>\#[ \t]*\w+)|"
            r"(?P<number>\b(?:0[xX][\da-fA-F_]+|0[bB][01_]+|\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d+)?[fFdDlL]?)\b)|"
            r"(?P<word>\b[A-Za-z_]\w*\b)|(?P<operator>[+*/%=!<>|&^~?:@-]+)|(?P<punctuation>[()\[\]{}.,;])"
        )
        self.rehighlight()

    def highlightBlock(self, text: str) -> None:
        offsets = [0]
        for character in text:
            offsets.append(offsets[-1] + (2 if ord(character) > 0xffff else 1))

        def paint(start: int, end: int, kind: str) -> None:
            self.setFormat(offsets[start], offsets[end] - offsets[start], self.formats[kind])

        position = 0
        state = self.previousBlockState()
        self.setCurrentBlockState(0)
        if state in self.delimiters:
            delimiter = self.delimiters[state]
            end = text.find(delimiter)
            position = len(text) if end < 0 else end + len(delimiter)
            paint(0, position, "comment" if state == 1 else "string")
            if end < 0:
                self.setCurrentBlockState(state)
                return
        while match := self.tokens.search(text, position):
            kind = match.lastgroup
            value = match.group()
            position = match.end()
            if kind == "multiline":
                state = 1 if value == "/*" else 2 if value == '"""' else 3
                delimiter = self.delimiters[state]
                end = text.find(delimiter, position)
                position = len(text) if end < 0 else end + len(delimiter)
                paint(match.start(), position, "comment" if state == 1 else "string")
                if end < 0:
                    self.setCurrentBlockState(state)
                    break
                continue
            if kind == "word":
                if value in {"True", "False", "None", "true", "false", "null"}:
                    kind = "number"
                elif value in self.controls:
                    kind = "control"
                elif value in self.types:
                    kind = "type"
                elif value in self.language_keywords[self.language]:
                    kind = "keyword"
                elif value[0].isupper():
                    kind = "type"
                elif self.call.match(text, position):
                    kind = "function"
            paint(match.start(), position, kind)


class DryRunWorker(QThread):
    def __init__(self, language: str, source: str, stdin: str):
        super().__init__()
        self.language, self.source, self.stdin = language, source, stdin
        self.result = TraceResult()

    def run(self) -> None:
        try:
            self.result = run_trace(self.language, self.source, self.stdin)
        except Exception as exc:
            self.result = TraceResult(error=str(exc))


class DryRunDialog(QDialog):
    def __init__(self, parent, language: str, source: str, stdin: str = "", samples=None):
        super().__init__(parent)
        self.setWindowTitle(f"Dry run · {language}")
        self.resize(1150, 780)
        self.setMinimumSize(900, 650)
        self.language, self.source = language, source
        self.samples = samples or []
        self.worker = None
        self.steps = []
        self.result = TraceResult()
        self.index = 0
        layout = QVBoxLayout(self)
        note = QLabel("Runs your program once, then replays recorded steps. Variables are shown before the highlighted line. Normal file/network actions still happen.")
        if language == "C":
            note.setText(note.text() + " C requires GCC/Clang and GDB. Values are undefined until initialized; C output appears at completion.")
        note.setWordWrap(True)
        layout.addWidget(note)
        input_row = QHBoxLayout()
        self.input_choice = QComboBox()
        self.input_choice.addItems([f"Sample {i + 1}" for i in range(len(self.samples))] + ["Custom input"])
        self.input_choice.currentIndexChanged.connect(self.choose_input)
        input_row.addWidget(self.input_choice)
        self.start_button = QPushButton("Start dry run")
        self.start_button.setObjectName("primary")
        self.start_button.clicked.connect(self.start_trace)
        input_row.addWidget(self.start_button)
        layout.addLayout(input_row)
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText("Standard input for this dry run")
        self.input.setMaximumHeight(85)
        self.input.setPlainText(self.samples[0].get("input", "") if self.samples else stdin)
        layout.addWidget(self.input)
        columns = QSplitter(Qt.Orientation.Horizontal)
        self.code = CodeEditor()
        self.code.setObjectName("code_editor")
        self.code.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.code.setReadOnly(True)
        self.highlighter = CodeHighlighter(self.code.document())
        self.highlighter.set_language(language)
        self.code.setPlainText(source)
        columns.addWidget(self.code)
        details = QWidget()
        details_layout = QVBoxLayout(details)
        details_layout.setContentsMargins(0, 0, 0, 0)
        details_layout.addWidget(QLabel("Current function locals · changed values appear in gold"))
        self.variables = QTableWidget(0, 3)
        self.variables.setHorizontalHeaderLabels(["Name", "Type", "Value"])
        self.variables.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.variables.verticalHeader().setVisible(False)
        self.variables.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.variables.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        details_layout.addWidget(self.variables, 2)
        details_layout.addWidget(QLabel("Output (C appears at completion)" if language == "C" else "Output so far"))
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        details_layout.addWidget(self.output, 1)
        columns.addWidget(details)
        columns.setSizes([680, 470])
        layout.addWidget(columns, 1)
        self.status = QLabel("Choose input, then start. Up to 400 execution snapshots are recorded.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        controls = QHBoxLayout()
        self.position = QLabel("No trace yet")
        controls.addWidget(self.position, 1)
        self.first = QPushButton("Restart")
        self.previous = QPushButton("◀ Previous")
        self.next = QPushButton("Next ▶")
        self.last = QPushButton("Last step")
        for button, action in [(self.first, lambda: self.show_step(0)), (self.previous, lambda: self.show_step(self.index - 1)), (self.next, lambda: self.show_step(self.index + 1)), (self.last, lambda: self.show_step(len(self.steps) - 1))]:
            button.clicked.connect(action)
            button.setEnabled(False)
            controls.addWidget(button)
        layout.addLayout(controls)

    def choose_input(self, index: int) -> None:
        self.input.setPlainText(self.samples[index].get("input", "") if index < len(self.samples) else "")

    def start_trace(self) -> None:
        if self.worker and self.worker.isRunning():
            return
        for widget in (self.start_button, self.input_choice, self.input, self.first, self.previous, self.next, self.last):
            widget.setEnabled(False)
        self.status.setText("Recording execution…")
        self.variables.setRowCount(0)
        self.output.clear()
        self.worker = DryRunWorker(self.language, self.source, self.input.toPlainText())
        self.worker.finished.connect(self.trace_ready)
        self.worker.start()

    def trace_ready(self) -> None:
        self.load_trace(self.worker.result)

    def load_trace(self, result: TraceResult) -> None:
        self.result = result
        self.steps = list(result.steps)
        if self.steps:
            self.steps.append({**self.steps[-1], "event": "finished", "output": result.output})
        for widget in (self.start_button, self.input_choice, self.input):
            widget.setEnabled(True)
        self.status.setText(("Stopped: " + result.error[:240]) if result.error else f"Recorded {len(result.steps)} snapshots. Move forward or backward to inspect execution.")
        self.status.setToolTip(result.error)
        self.code.setExtraSelections([])
        if self.steps:
            self.show_step(0)
        else:
            self.position.setText("No execution steps")
            self.output.setPlainText(result.error or result.output or "No executable lines were recorded.")

    def show_step(self, index: int) -> None:
        if not 0 <= index < len(self.steps):
            return
        self.index = index
        step = self.steps[index]
        previous = self.steps[index - 1].get("locals", {}) if index else {}
        values = step.get("locals", {})
        self.variables.setRowCount(len(values))
        for row, (name, value) in enumerate(values.items()):
            for col, text in enumerate((name, value["type"], value["value"])):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                if previous.get(name) != value:
                    item.setForeground(QColor("#f3d98b"))
                self.variables.setItem(row, col, item)
        block = self.code.document().findBlockByNumber(step["line"] - 1)
        if block.isValid():
            selection = QTextEdit.ExtraSelection()
            selection.cursor = QTextCursor(block)
            selection.format.setBackground(QColor("#45402b"))
            selection.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
            self.code.setExtraSelections([selection])
            self.code.setTextCursor(QTextCursor(block))
            self.code.ensureCursorVisible()
        finished = step.get("event") == "finished"
        label = "Execution finished · last captured variables" if finished else ("Returning from" if step.get("event") == "return" else "Before") + f" line {step['line']} · {step['function']}"
        self.position.setText(f"Step {index + 1}/{len(self.steps)} · {label}")
        text = step.get("output", "")
        if finished and self.result.error:
            text += "\n" + self.result.error
        self.output.setPlainText(text)
        self.first.setEnabled(index > 0)
        self.previous.setEnabled(index > 0)
        self.next.setEnabled(index + 1 < len(self.steps))
        self.last.setEnabled(index + 1 < len(self.steps))

    def reject(self) -> None:
        if self.worker and self.worker.isRunning():
            self.status.setText("Please wait for the bounded trace recording to finish before closing.")
            return
        super().reject()

    def closeEvent(self, event) -> None:
        if self.worker and self.worker.isRunning():
            self.status.setText("Please wait for the bounded trace recording to finish before closing.")
            event.ignore()
            return
        super().closeEvent(event)


class RunnerWorker(QThread):
    finished_with_results = Signal(object, bool)

    def __init__(self, language: str, source: str, cases: list[dict[str, str]], hidden: bool, *, compile_only: bool = False):
        super().__init__()
        self.language = language
        self.source = source
        self.cases = cases
        self.hidden = hidden
        self.compile_only = compile_only

    def run(self) -> None:
        try:
            results = run_cases(self.language, self.source, self.cases, compile_only=self.compile_only)
        except Exception as exc:  # Surface runner failures without closing the app.
            results = [CaseResult(False, error=str(exc))]
        self.finished_with_results.emit(results, self.hidden)


class CodePracticeWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("CodePractice Studio")
        self.setWindowIcon(QIcon(str(resource_path("assets/app.ico"))))
        self.setMinimumSize(1180, 760)
        self.resize(1440, 900)
        self.questions: list[dict] = []
        self.current_question: dict | None = None
        self._loading_question = False
        self._active_editor_key: tuple[str, str] | None = None
        self._drafts: dict[tuple[str, str], str] = {}
        self.metric_values: dict[str, QLabel] = {}
        self.worker: RunnerWorker | None = None
        self.playground_worker: RunnerWorker | None = None
        self.pending_question: dict | None = None
        self.pending_language = ""

        self.setStyleSheet(self.stylesheet())
        self.build_shell()
        self.refresh_data()
        self.show_page(0)

    @staticmethod
    def stylesheet() -> str:
        return """
        QWidget { color:#e5e5e5; font-family:'Segoe UI',Arial,sans-serif; font-size:13px; }
        QMainWindow, QWidget#root { background:#101010; }
        QDialog, QMessageBox { background:#262626; }
        QWidget#sidebar { background:#191919; border-bottom:1px solid #414141; }
        QLabel#brand { color:#f3f7ff; font-size:18px; font-weight:700; padding:6px; }
        QLabel#side_note, QLabel#muted { color:#b1b1b1; font-size:12px; }
        QLabel#local_status { color:#79e7cf; background:#163b3b; border:1px solid #265953; border-radius:11px; padding:4px 10px; font-size:11px; }
        QPushButton#nav { background:transparent; color:#bdbdbd; border:1px solid transparent; padding:9px 12px; border-radius:6px; }
        QPushButton#nav:hover { background:#2b2b2b; color:#e6f0ff; }
        QPushButton#nav[selected="true"] { background:#333333; color:#b9d9ff; border:1px solid #555555; border-bottom:2px solid #68b5ff; }
        QLabel#page_title { font-size:25px; font-weight:700; color:#f3f7ff; }
        QLabel#page_subtitle { color:#b1b1b1; }
        QFrame#card { background:#262626; border:1px solid #414141; border-radius:9px; }
        QFrame#card[panel="description"] { border-top:2px solid #619cff; }
        QFrame#card[panel="editor"] { border-top:2px solid #37cbb4; }
        QFrame#card[panel="results"] { border-top:2px solid #dfb45e; }
        QFrame#callout { background:#153b3a; border:1px solid #29645b; border-radius:8px; }
        QLabel#section_title { color:#b9d5ff; font-size:14px; font-weight:600; padding:3px 0; }
        QLabel#verdict { font-size:19px; font-weight:700; color:#b1b1b1; }
        QLabel#verdict[verdict="pass"] { color:#45d483; }
        QLabel#verdict[verdict="fail"] { color:#ff6565; }
        QPushButton { background:#333333; color:#c4ddff; border:1px solid #505050; border-radius:6px; padding:9px 14px; font-weight:600; }
        QPushButton:hover { background:#414141; border-color:#6797c9; }
        QPushButton:pressed { background:#252525; }
        QPushButton#primary { background:#356fce; color:white; border:1px solid #6197ee; }
        QPushButton#primary:hover { background:#437fe0; }
        QPushButton[tone="run"] { background:#12675d; color:#edfff9; border:1px solid #369b8c; }
        QPushButton[tone="run"]:hover { background:#197e70; }
        QPushButton[tone="compile"] { background:#3d321f; color:#ffda93; border:1px solid #8c7040; }
        QPushButton[tone="compile"]:hover { background:#554426; }
        QPushButton:focus { border:1px solid #8fc7ff; }
        QPushButton:disabled, QPushButton#primary:disabled, QPushButton#nav:disabled { color:#8191a8; background:#252525; border-color:#3d3d3d; }
        QComboBox { background:#303030; color:#dceaff; border:1px solid #505050; border-radius:6px; padding:7px 10px; min-height:20px; }
        QComboBox:hover { border-color:#6797c9; }
        QComboBox QAbstractItemView { background:#303030; color:#e5e5e5; selection-background-color:#2d5280; }
        QTextBrowser, QPlainTextEdit, QListWidget, QTableWidget { background:#262626; border:1px solid #414141; border-radius:6px; padding:10px; selection-background-color:#2a5380; selection-color:#ffffff; }
        QPlainTextEdit:focus, QListWidget:focus { border-color:#6499de; }
        QTextBrowser#problem, QTextBrowser#output { border:0; }
        QPlainTextEdit#code_editor { font-family:Consolas,'Cascadia Code',monospace; font-size:14px; background:#1e1e1e; color:#e5e5e5; border:1px solid #3b3b3b; border-radius:7px; padding:12px; }
        QPlainTextEdit#code_editor:focus { border:1px solid #4f86be; }
        QTabBar { background:transparent; border:0; }
        QTabBar::tab { background:#282828; padding:8px 14px; margin-right:5px; border:1px solid #414141; border-radius:5px; }
        QTabBar::tab:selected { background:#3b3b3b; border-color:#666666; }
        QTabBar::tab:hover { background:#333333; }
        QSplitter::handle { background:#101010; }
        QSplitter::handle:hover { background:#505050; }
        QScrollBar:vertical { background:#262626; width:10px; }
        QScrollBar::handle:vertical { background:#606060; min-height:25px; border-radius:5px; }
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; }
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background:transparent; }
        QScrollBar:horizontal { background:#262626; height:10px; }
        QScrollBar::handle:horizontal { background:#606060; min-width:25px; border-radius:5px; }
        QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width:0; }
        QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background:transparent; }
        QScrollArea { border:0; background:transparent; }
        QHeaderView::section { background:#303030; color:#c4ddff; border:0; padding:10px; font-weight:700; }
        QTableWidget { gridline-color:#414141; }
        QListWidget::item { padding:8px; border-bottom:1px solid #3a3a3a; }
        QListWidget::item:selected { background:#3d3d3d; color:#ffffff; }
        QToolTip { color:#e5e5e5; background:#333333; border:1px solid #666666; padding:5px; }
        """

    def build_shell(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        side = QHBoxLayout(sidebar)
        side.setContentsMargins(12, 6, 12, 6)
        side.setSpacing(8)
        logo = QLabel()
        logo.setPixmap(self.windowIcon().pixmap(26, 26))
        side.addWidget(logo)
        brand = QLabel("CodePractice")
        brand.setObjectName("brand")
        side.addWidget(brand)
        side.addSpacing(20)

        self.nav_buttons: list[QPushButton] = []
        for index, name in enumerate(["Practice", "My questions", "Add a question", "Progress", "Settings", "Code playground"]):
            button = QPushButton(name)
            button.setObjectName("nav")
            button.setProperty("selected", False)
            button.clicked.connect(lambda checked=False, i=index: self.show_page(i))
            side.addWidget(button)
            self.nav_buttons.append(button)
        shortcuts = QPushButton("⌨")
        shortcuts.setToolTip("Keyboard shortcuts (F1)")
        shortcuts.setAccessibleName("Keyboard shortcuts")
        shortcuts.clicked.connect(self.show_shortcuts)
        side.addWidget(shortcuts)
        self.shortcuts_action = QAction("Keyboard shortcuts", self)
        self.shortcuts_action.setShortcut("F1")
        self.shortcuts_action.triggered.connect(self.show_shortcuts)
        self.addAction(self.shortcuts_action)
        side.addStretch(1)
        local_note = QLabel("●  Local workspace")
        local_note.setObjectName("local_status")
        side.addWidget(local_note, 0, Qt.AlignmentFlag.AlignVCenter)

        self.pages = QStackedWidget()
        self.pages.addWidget(self.make_practice_page())
        self.pages.addWidget(self.make_questions_page())
        self.pages.addWidget(self.make_add_page())
        self.pages.addWidget(self.make_progress_page())
        self.pages.addWidget(self.make_settings_page())
        self.pages.addWidget(self.make_playground_page())
        outer.addWidget(sidebar)
        outer.addWidget(self.pages, 1)
        self.setCentralWidget(root)

    def page_container(self, title: str, subtitle: str) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(25, 21, 25, 24)
        layout.setSpacing(13)
        heading = QLabel(title)
        heading.setObjectName("page_title")
        sub = QLabel(subtitle)
        sub.setObjectName("page_subtitle")
        layout.addWidget(heading)
        layout.addWidget(sub)
        return page, layout

    @staticmethod
    def card() -> QFrame:
        frame = QFrame()
        frame.setObjectName("card")
        return frame

    @staticmethod
    def make_section(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("section_title")
        return label

    def make_practice_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(9, 9, 9, 9)
        layout.setSpacing(9)
        question_row = QHBoxLayout()
        question_row.addWidget(QLabel("Question"))
        self.question_combo = QComboBox()
        self.question_combo.currentIndexChanged.connect(self.on_question_changed)
        question_row.addWidget(self.question_combo, 1)
        self.run_button = QPushButton("▶  Run samples")
        self.run_button.setProperty("tone", "run")
        self.run_button.clicked.connect(lambda: self.start_run(False))
        self.submit_button = QPushButton("✓  Submit solution")
        self.submit_button.setObjectName("primary")
        self.submit_button.clicked.connect(lambda: self.start_run(True))
        self.dry_run_button = QPushButton("▷  Dry run")
        self.dry_run_button.clicked.connect(lambda: self.show_dry_run(False))
        question_row.addWidget(self.dry_run_button)
        question_row.addWidget(self.run_button)
        question_row.addWidget(self.submit_button)
        layout.addLayout(question_row)

        columns = QSplitter(Qt.Orientation.Horizontal)
        columns.setHandleWidth(7)
        columns.setChildrenCollapsible(False)
        left = self.card()
        left.setProperty("panel", "description")
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(12, 10, 12, 10)
        left_layout.addWidget(self.make_section("▤  Description"))
        self.problem_text = QTextBrowser()
        self.problem_text.setObjectName("problem")
        self.problem_text.document().setDefaultStyleSheet("h2 { color:#f3f7ff; } h3 { color:#a8caff; } pre { color:#d3e5ff; }")
        self.problem_text.setOpenExternalLinks(False)
        left_layout.addWidget(self.problem_text, 1)

        workspace = QSplitter(Qt.Orientation.Vertical)
        workspace.setHandleWidth(7)
        workspace.setChildrenCollapsible(False)
        right = self.card()
        right.setProperty("panel", "editor")
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(12, 10, 12, 10)
        controls = QHBoxLayout()
        controls.addWidget(self.make_section("</>  Code"))
        controls.addStretch(1)
        controls.addWidget(QLabel("Language"))
        self.language_combo = QComboBox()
        self.language_combo.currentTextChanged.connect(self.on_language_changed)
        controls.addWidget(self.language_combo)
        right_layout.addLayout(controls)
        self.editor = CodeEditor()
        self.editor.save_requested.connect(lambda: self.save_source(self.editor, self.language_combo.currentText()))
        self.editor.open_requested.connect(self.open_source_shortcut)
        self.editor.setObjectName("code_editor")
        self.editor.setPlaceholderText("Write your code here…")
        self.editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.highlighter = CodeHighlighter(self.editor.document())
        self.editor.textChanged.connect(self.store_editor_draft)
        self.editor.setTabStopDistance(self.editor.fontMetrics().horizontalAdvance(" ") * 4)
        right_layout.addWidget(self.editor, 1)
        editor_note = QLabel("Standard input / output  ·  Complete program required")
        editor_note.setObjectName("muted")
        right_layout.addWidget(editor_note)

        result_card = self.card()
        result_card.setProperty("panel", "results")
        result_layout = QVBoxLayout(result_card)
        result_layout.setContentsMargins(16, 10, 16, 10)
        result_layout.addWidget(self.make_section("☑  Test cases   /   Test result"))
        self.result_heading = QLabel("Run your code to see results")
        self.result_heading.setObjectName("verdict")
        result_layout.addWidget(self.result_heading)
        self.case_tabs = QTabBar()
        self.case_tabs.setExpanding(False)
        self.case_tabs.setUsesScrollButtons(True)
        self.case_tabs.setAccessibleName("Test case results")
        self.case_tabs.currentChanged.connect(self.show_case_result)
        result_layout.addWidget(self.case_tabs)
        self.results_text = QTextBrowser()
        self.results_text.setObjectName("output")
        self.results_text.setOpenExternalLinks(False)
        self.results_text.setMinimumHeight(120)
        self.results_text.setPlainText("Run samples to compare your output with the expected answer. Submit to check hidden cases.")
        result_layout.addWidget(self.results_text, 1)
        self._case_results: list[CaseResult] = []
        self._result_cases: list[dict[str, str]] = []
        self._results_hidden = False
        workspace.addWidget(right)
        workspace.addWidget(result_card)
        workspace.setSizes([400, 380])
        columns.addWidget(left)
        columns.addWidget(workspace)
        columns.setSizes([620, 790])
        layout.addWidget(columns, 1)
        return page

    def make_playground_page(self) -> QWidget:
        page, layout = self.page_container("Code playground", "Write a complete program, compile or check it, and run it with your own input. No question required.")
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Language"))
        self.playground_language = QComboBox()
        self.playground_language.addItems(["Python", "Java", "C"])
        controls.addWidget(self.playground_language)
        controls.addStretch(1)
        self.playground_open = QPushButton("Open code…")
        self.playground_open.clicked.connect(self.open_playground_code)
        controls.addWidget(self.playground_open)
        self.playground_save = QPushButton("Save code…")
        self.playground_save.clicked.connect(self.save_playground_code)
        controls.addWidget(self.playground_save)
        self.playground_dry_run = QPushButton("▷  Dry run")
        self.playground_dry_run.clicked.connect(lambda: self.show_dry_run(True))
        controls.addWidget(self.playground_dry_run)
        self.playground_autocorrect = QPushButton("Autocorrect…")
        self.playground_autocorrect.setToolTip("Preview offline typo and simple syntax corrections before applying")
        self.playground_autocorrect.clicked.connect(self.autocorrect_playground)
        controls.addWidget(self.playground_autocorrect)
        self.playground_compile = QPushButton("Compile / Check")
        self.playground_compile.setProperty("tone", "compile")
        self.playground_compile.clicked.connect(lambda: self.start_playground(True))
        controls.addWidget(self.playground_compile)
        self.playground_run = QPushButton("▶  Run code")
        self.playground_run.setObjectName("primary")
        self.playground_run.clicked.connect(lambda: self.start_playground(False))
        controls.addWidget(self.playground_run)
        layout.addLayout(controls)
        self.playground_editor = CodeEditor()
        self.playground_editor.save_requested.connect(self.save_playground_code)
        self.playground_editor.open_requested.connect(self.open_playground_code)
        self.playground_editor.setObjectName("code_editor")
        self.playground_editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.playground_highlighter = CodeHighlighter(self.playground_editor.document())
        self._playground_drafts = {
            "Python": 'print("Hello, world!")\n',
            "Java": 'public class Main {\n    public static void main(String[] args) {\n        System.out.println("Hello, world!");\n    }\n}\n',
            "C": '#include <stdio.h>\n\nint main(void) {\n    printf("Hello, world!\\n");\n    return 0;\n}\n',
        }
        self._playground_active_language = "Python"
        self._playground_saved = dict(self._playground_drafts)
        self._playground_paths: dict[str, str] = {}
        self.playground_editor.setPlainText(self._playground_drafts["Python"])
        self.playground_language.currentTextChanged.connect(self.change_playground_language)
        panels = QSplitter(Qt.Orientation.Vertical)
        panels.setChildrenCollapsible(False)
        panels.addWidget(self.playground_editor)
        io_panel = QWidget()
        io_layout = QHBoxLayout(io_panel)
        io_layout.setContentsMargins(0, 0, 0, 0)
        for label, attribute, read_only in [("Input (stdin)", "playground_input", False), ("Output / compiler messages", "playground_output", True)]:
            card = self.card()
            card_layout = QVBoxLayout(card)
            card_layout.addWidget(self.make_section(label))
            editor = QPlainTextEdit()
            editor.setReadOnly(read_only)
            editor.setPlaceholderText("Output appears here." if read_only else "Enter the input your program reads, then select Run code.")
            setattr(self, attribute, editor)
            card_layout.addWidget(editor)
            io_layout.addWidget(card)
        panels.addWidget(io_panel)
        panels.setSizes([470, 220])
        layout.addWidget(panels, 1)
        self.playground_status = QLabel("Ready · Python checks syntax; Java and C compile without running. Java must use public class Main.")
        self.playground_status.setObjectName("muted")
        self.playground_status.setWordWrap(True)
        layout.addWidget(self.playground_status)
        return page

    def change_playground_language(self, language: str) -> None:
        self._playground_drafts[self._playground_active_language] = self.playground_editor.toPlainText()
        self._playground_active_language = language
        self.playground_highlighter.set_language(language)
        self.playground_editor.setPlainText(self._playground_drafts[language])
        self.playground_output.clear()
        self.playground_status.setText("Ready · Save code to keep a copy on disk. Java programs must use public class Main.")

    def start_playground(self, compile_only: bool) -> None:
        if self.playground_worker and self.playground_worker.isRunning():
            return
        self._playground_compile_only = compile_only
        for widget in (self.playground_compile, self.playground_run, self.playground_language, self.playground_open, self.playground_dry_run, self.playground_autocorrect):
            widget.setEnabled(False)
        self.playground_output.clear()
        self.playground_status.setText("Checking code…" if compile_only else "Running code…")
        self.playground_worker = RunnerWorker(
            self.playground_language.currentText(), self.playground_editor.toPlainText(),
            [{"input": self.playground_input.toPlainText()}], False, compile_only=compile_only,
        )
        self.playground_worker.finished_with_results.connect(self.show_playground_result)
        self.playground_worker.start()

    def show_playground_result(self, results: list[CaseResult], _hidden: bool) -> None:
        result = results[0]
        if result.error:
            self.playground_status.setText("Time limit exceeded" if result.timed_out else "Code failed · see the error below")
            self.playground_output.setPlainText(result.actual + ("\n" if result.actual else "") + result.error)
        elif self._playground_compile_only:
            self.playground_status.setText("Code checked successfully · your program was not run")
            self.playground_output.setPlainText("Syntax check passed." if self.playground_language.currentText() == "Python" else "Compilation successful.")
        else:
            self.playground_status.setText("Program finished successfully")
            self.playground_output.setPlainText(result.actual or "(no output)")
        for widget in (self.playground_compile, self.playground_run, self.playground_language, self.playground_open, self.playground_dry_run, self.playground_autocorrect):
            widget.setEnabled(True)

    def autocorrect_playground(self) -> None:
        if self.playground_worker and self.playground_worker.isRunning():
            return
        source = self.playground_editor.toPlainText()
        language = self.playground_language.currentText()
        try:
            corrected, notes = suggest_corrections(language, source)
        except ValueError as exc:
            QMessageBox.information(self, "Autocorrect", str(exc))
            return
        if corrected == source:
            self.start_playground(True)
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Autocorrect · review changes")
        dialog.resize(850, 650)
        layout = QVBoxLayout(dialog)
        note = QLabel("Review offline name and syntax suggestions. Ambiguous names and logic errors need your judgment; declare undefined variables with your intended values. Applying checks compilation without running or saving code. Ctrl+Z undoes all changes.")
        note.setWordWrap(True)
        layout.addWidget(note)
        preview = QPlainTextEdit()
        preview.setReadOnly(True)
        preview.setFont(self.playground_editor.font())
        preview.setPlainText("\n".join(notes) + "\n\n" + "".join(unified_diff(
            [line + "\n" for line in source.splitlines()], [line + "\n" for line in corrected.splitlines()],
            fromfile="Original", tofile="Suggested", lineterm="\n")))
        layout.addWidget(preview)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(dialog.reject)
        buttons.addWidget(cancel)
        apply = QPushButton("Apply corrections")
        apply.setObjectName("primary")
        apply.clicked.connect(dialog.accept)
        buttons.addWidget(apply)
        layout.addLayout(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if source != self.playground_editor.toPlainText() or language != self.playground_language.currentText():
            self.playground_status.setText("Code changed while previewing · run Autocorrect again.")
            return
        self.playground_editor.clear_extra_cursors()
        cursor = self.playground_editor.textCursor()
        cursor.beginEditBlock()
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.insertText(corrected)
        cursor.endEditBlock()
        self.playground_editor.setTextCursor(cursor)
        self.playground_output.clear()
        self.start_playground(True)

    def show_dry_run(self, playground: bool) -> None:
        worker = self.playground_worker if playground else self.worker
        if worker and worker.isRunning():
            return
        editor = self.playground_editor if playground else self.editor
        language = (self.playground_language if playground else self.language_combo).currentText()
        if not editor.toPlainText().strip():
            QMessageBox.information(self, "Dry run", "Enter your code first.")
            return
        samples = [] if playground else (self.current_question or {}).get("samples", [])
        stdin = self.playground_input.toPlainText() if playground else ""
        self.dry_run_dialog = DryRunDialog(self, language, editor.toPlainText(), stdin, samples)
        self.dry_run_dialog.exec()

    def open_playground_code(self) -> None:
        if self.playground_worker and self.playground_worker.isRunning():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Open code", "", "Source code (*.py *.java *.c)")
        if not path:
            return
        source = Path(path)
        language = {".py": "Python", ".java": "Java", ".c": "C"}.get(source.suffix.lower())
        try:
            if not language:
                raise ValueError("Choose a Python (.py), Java (.java), or C (.c) source file.")
            if source.stat().st_size > 240_000:
                raise ValueError("Code is too large. Keep it under 60,000 characters.")
            content = source.read_text(encoding="utf-8-sig")
            if len(content) > 60_000:
                raise ValueError("Code is too large. Keep it under 60,000 characters.")
        except (OSError, UnicodeError, ValueError) as exc:
            QMessageBox.critical(self, "Could not open code", str(exc))
            return
        current = self.playground_editor.toPlainText() if language == self._playground_active_language else self._playground_drafts[language]
        if current != self._playground_saved[language]:
            answer = QMessageBox.question(
                self, "Unsaved code", f"Replace your unsaved {language} code? Choose No to keep it and save it first.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.playground_language.setCurrentText(language)
        self.playground_editor.setPlainText(content)
        self._playground_drafts[language] = content
        self._playground_saved[language] = content
        self._playground_paths[language] = path
        self.playground_output.clear()
        self.playground_status.setText(f"Opened: {path}")

    def save_playground_code(self) -> None:
        language = self.playground_language.currentText()
        path = self.save_source(self.playground_editor, language, self._playground_paths.get(language, ""))
        if not path:
            return
        self.playground_status.setText(f"Saved: {path}")
        self._playground_saved[language] = self.playground_editor.toPlainText()
        self._playground_paths[language] = path

    def save_source(self, editor: CodeEditor, language: str, initial_path: str = "") -> str:
        if language not in ("Python", "Java", "C"):
            return ""
        filename, file_filter = {"Python": ("solution.py", "Python (*.py)"), "Java": ("Main.java", "Java (*.java)"), "C": ("solution.c", "C (*.c)")}[language]
        path, _ = QFileDialog.getSaveFileName(self, "Save code", initial_path or filename, file_filter)
        if not path:
            return ""
        target = QSaveFile(path)
        content = editor.toPlainText().encode("utf-8")
        if not target.open(QIODevice.OpenModeFlag.WriteOnly) or target.write(content) != len(content) or not target.commit():
            QMessageBox.critical(self, "Could not save code", target.errorString())
            return ""
        return path

    def open_source_shortcut(self) -> None:
        self.show_page(5)
        self.open_playground_code()

    def show_shortcuts(self) -> None:
        rows = [
            ("Ctrl+Alt+Up / Down", "Add a cursor on the line above / below"),
            ("Escape", "Clear extra cursors"),
            ("Alt+Up / Down", "Move the current or selected lines"),
            ("Shift+Alt+Up / Down", "Duplicate the current or selected lines"),
            ("Ctrl+/", "Comment / uncomment selected lines"),
            ("Tab / Shift+Tab", "Indent / unindent"),
            ("Ctrl+F", "Find text"),
            ("F3 / Shift+F3", "Find next / previous"),
            ("Ctrl+H", "Replace all occurrences (one Undo)"),
            ("Ctrl+S", "Save the editor code to a file"),
            ("Ctrl+O", "Open source code in the playground"),
            ("Ctrl+C / X / V", "Copy / cut / paste; supports extra cursors"),
            ("Ctrl+Z / Ctrl+Y or Ctrl+Shift+Z", "Undo / redo"),
            ("Ctrl+A", "Select all"),
            ("Ctrl+Left / Right", "Move by word (Shift extends selection)"),
            ("Ctrl+Home / End", "Go to the start / end of the file"),
            ("F1", "Show this guide"),
        ]
        table = "<table cellpadding='5'>" + "".join(f"<tr><td><b>{escape(keys)}</b></td><td>{escape(action)}</td></tr>" for keys, action in rows) + "</table>"
        QMessageBox.information(self, "Keyboard shortcuts", table)

    def make_add_page(self) -> QWidget:
        page, layout = self.page_container("Add a question", "Paste one structured GPT response. The app separates it and checks the format.")
        callout = QFrame()
        callout.setObjectName("callout")
        callout_layout = QHBoxLayout(callout)
        callout_layout.setContentsMargins(13, 9, 13, 9)
        callout_layout.addWidget(QLabel("Ask GPT to follow the included prompt, paste its complete response once, then review before saving."))
        layout.addWidget(callout)

        columns = QHBoxLayout()
        columns.setSpacing(13)
        paste_card = self.card()
        paste_layout = QVBoxLayout(paste_card)
        paste_layout.setContentsMargins(15, 14, 15, 14)
        paste_heading = QHBoxLayout()
        paste_heading.addWidget(self.make_section("1 · Question package"))
        paste_heading.addStretch(1)
        load_button = QPushButton("Load example")
        load_button.clicked.connect(self.load_example)
        paste_heading.addWidget(load_button)
        paste_layout.addLayout(paste_heading)
        self.package_editor = QPlainTextEdit()
        self.package_editor.textChanged.connect(self.invalidate_package_preview)
        self.package_editor.setPlaceholderText("Paste the complete tagged question package here…")
        self.package_editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        paste_layout.addWidget(self.package_editor, 1)
        parse_row = QHBoxLayout()
        self.parse_button = QPushButton("Parse question package")
        self.parse_button.setObjectName("primary")
        self.parse_button.clicked.connect(self.parse_current_package)
        parse_row.addWidget(self.parse_button)
        self.parse_status = QLabel("Ready to paste")
        self.parse_status.setObjectName("muted")
        parse_row.addWidget(self.parse_status, 1)
        paste_layout.addLayout(parse_row)
        self.preview_text = QLabel("Your parsed question preview will appear here.")
        self.preview_text.setWordWrap(True)
        self.preview_text.setObjectName("muted")
        paste_layout.addWidget(self.preview_text)
        self.save_question_button = QPushButton("Save question")
        self.save_question_button.setObjectName("primary")
        self.save_question_button.setEnabled(False)
        self.save_question_button.clicked.connect(self.save_parsed_question)
        paste_layout.addWidget(self.save_question_button)

        prompt_card = self.card()
        prompt_layout = QVBoxLayout(prompt_card)
        prompt_layout.setContentsMargins(15, 14, 15, 14)
        prompt_heading = QHBoxLayout()
        prompt_heading.addWidget(self.make_section("2 · Prompt for GPT"))
        prompt_heading.addStretch(1)
        copy_button = QPushButton("Copy prompt")
        copy_button.clicked.connect(self.copy_prompt)
        prompt_heading.addWidget(copy_button)
        prompt_layout.addLayout(prompt_heading)
        prompt_help = QLabel("This exact format lets the app recognize the problem, visible samples, hidden tests, and starter code.")
        prompt_help.setWordWrap(True)
        prompt_help.setObjectName("muted")
        prompt_layout.addWidget(prompt_help)
        self.prompt_text = QPlainTextEdit()
        self.prompt_text.setReadOnly(True)
        self.prompt_text.setPlainText(format_prompt())
        self.prompt_text.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        prompt_layout.addWidget(self.prompt_text, 1)
        columns.addWidget(paste_card, 6)
        columns.addWidget(prompt_card, 5)
        layout.addLayout(columns, 1)
        return page

    def make_questions_page(self) -> QWidget:
        page, layout = self.page_container("My questions", "Your saved practice set, stored locally on this computer.")
        body = QHBoxLayout()
        self.saved_question_list = QListWidget()
        self.saved_question_list.setWordWrap(True)
        self.saved_question_list.currentRowChanged.connect(self.show_saved_question)
        self.saved_question_list.setMinimumWidth(280)
        detail_card = self.card()
        detail_layout = QVBoxLayout(detail_card)
        detail_layout.setContentsMargins(17, 16, 17, 16)
        self.saved_question_detail = QLabel("Select a question to see its details.")
        self.saved_question_detail.setWordWrap(True)
        self.saved_question_detail.setAlignment(Qt.AlignmentFlag.AlignTop)
        detail_layout.addWidget(self.saved_question_detail, 1)
        self.delete_question_button = QPushButton("Delete selected question")
        self.delete_question_button.clicked.connect(self.delete_selected_question)
        detail_layout.addWidget(self.delete_question_button, 0, Qt.AlignmentFlag.AlignRight)
        body.addWidget(self.saved_question_list, 2)
        body.addWidget(detail_card, 5)
        layout.addLayout(body, 1)
        return page

    def make_progress_page(self) -> QWidget:
        page, layout = self.page_container("Progress", "Review your recent submissions and see how your practice is going.")
        metrics = QHBoxLayout()
        self.metric_submissions = self.metric_card("Submissions", "0")
        self.metric_solved = self.metric_card("Questions cleared", "0")
        self.metric_tests = self.metric_card("Hidden tests passed", "0/0")
        metrics.addWidget(self.metric_submissions)
        metrics.addWidget(self.metric_solved)
        metrics.addWidget(self.metric_tests)
        layout.addLayout(metrics)
        layout.addWidget(self.make_section("Recent submissions"))
        self.attempt_table = QTableWidget(0, 5)
        self.attempt_table.setHorizontalHeaderLabels(["Question", "Language", "Passed", "Result", "Time"])
        self.attempt_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.attempt_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.attempt_table.verticalHeader().setVisible(False)
        self.attempt_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.attempt_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        layout.addWidget(self.attempt_table, 1)
        return page

    def metric_card(self, title: str, value: str) -> QFrame:
        card = self.card()
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(15, 13, 15, 13)
        title_label = QLabel(title)
        title_label.setObjectName("muted")
        value_label = QLabel(value)
        value_label.setStyleSheet("font-size:24px;font-weight:700;color:#8cbcff;")
        card_layout.addWidget(title_label)
        card_layout.addWidget(value_label)
        self.metric_values[title] = value_label
        return card

    def make_settings_page(self) -> QWidget:
        page, layout = self.page_container("Settings & setup", "Check which offline language tools are available on this computer.")
        tools_card = self.card()
        tools_layout = QVBoxLayout(tools_card)
        tools_layout.setContentsMargins(17, 15, 17, 15)
        tools_layout.addWidget(self.make_section("Language tools"))
        self.tools_status = QLabel()
        self.tools_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        tools_layout.addWidget(self.tools_status)
        layout.addWidget(tools_card)
        safety_card = self.card()
        safety_layout = QVBoxLayout(safety_card)
        safety_layout.setContentsMargins(17, 15, 17, 15)
        safety_layout.addWidget(self.make_section("Offline execution and safety"))
        safety = QLabel(
            "Code is run locally in a temporary folder and the temporary files are removed afterward. "
            "The app does not need a web server or an internet connection to practice. Java and C need "
            "their own local compiler installations. This local runner is for your own practice; do not "
            "use it to execute code from strangers or expose it as a public service."
        )
        safety.setWordWrap(True)
        safety_layout.addWidget(safety)
        layout.addWidget(safety_card)
        data_card = self.card()
        data_layout = QVBoxLayout(data_card)
        data_layout.setContentsMargins(17, 15, 17, 15)
        data_layout.addWidget(self.make_section("Your data"))
        data = QLabel("Questions and submission summaries are saved as JSON. In the packaged Windows app they are stored in your local AppData folder. Your code editor contents are not saved as submissions.")
        data.setWordWrap(True)
        data_layout.addWidget(data)
        layout.addWidget(data_card)
        layout.addStretch(1)
        return page

    def show_page(self, index: int) -> None:
        self.pages.setCurrentIndex(index)
        for i, button in enumerate(self.nav_buttons):
            button.setProperty("selected", i == index)
            button.style().unpolish(button)
            button.style().polish(button)
        if index == 0:
            self.refresh_practice()
        elif index == 1:
            self.refresh_question_list()
        elif index == 3:
            self.refresh_progress()
        elif index == 4:
            self.refresh_tools()

    def refresh_data(self) -> None:
        self.questions = list_questions()
        self.refresh_question_combo()
        self.refresh_question_list()
        self.refresh_progress()
        self.refresh_tools()

    def refresh_question_combo(self) -> None:
        old_id = self.question_combo.currentData()
        self.question_combo.blockSignals(True)
        self.question_combo.clear()
        for question in self.questions:
            self.question_combo.addItem(f"{question.get('title', 'Untitled')}  ·  {question.get('difficulty', 'Easy')}", question.get("id"))
        if old_id:
            index = self.question_combo.findData(old_id)
            if index >= 0:
                self.question_combo.setCurrentIndex(index)
        self.question_combo.blockSignals(False)
        self.refresh_practice()

    def on_question_changed(self, _index: int) -> None:
        if self._active_editor_key:
            self._drafts[self._active_editor_key] = self.editor.toPlainText()
        self._active_editor_key = None
        self.refresh_practice()

    def on_language_changed(self, language: str) -> None:
        if self._loading_question or not language or not self.current_question:
            return
        if self._active_editor_key:
            self._drafts[self._active_editor_key] = self.editor.toPlainText()
        key = (str(self.current_question.get("id")), language)
        self.highlighter.set_language(language)
        self._loading_question = True
        self._active_editor_key = key
        self.editor.setPlainText(self._drafts.get(key, self.current_question.get("starter_code", {}).get(language, "")))
        self._loading_question = False

    def store_editor_draft(self) -> None:
        if self._active_editor_key and not self._loading_question:
            self._drafts[self._active_editor_key] = self.editor.toPlainText()

    def refresh_practice(self) -> None:
        self.clear_results()
        question_id = self.question_combo.currentData()
        self.current_question = next((q for q in self.questions if q.get("id") == question_id), None)
        if not self.current_question:
            self._loading_question = True
            self._active_editor_key = None
            self.problem_text.setPlainText(
                "Your question library is empty.\n\n"
                "1. Open ‘Add a question’.\n2. Copy the prompt and ask GPT for one tagged package.\n"
                "3. Paste the response, parse it, and save the question."
            )
            self.language_combo.blockSignals(True)
            self.language_combo.clear()
            self.language_combo.blockSignals(False)
            self.editor.clear()
            self.editor.setEnabled(False)
            self.run_button.setEnabled(False)
            self.submit_button.setEnabled(False)
            self.dry_run_button.setEnabled(False)
            self._loading_question = False
            return

        q = self.current_question
        parts = [f"<h2>{escape(q.get('title', 'Untitled'))}</h2>",
                 f"<p style='color:#7ddfc4'>{escape(q.get('difficulty', 'Easy'))} · {escape(', '.join(q.get('topics', [])))}</p>",
                 f"<p>{escape(q.get('problem', '')).replace(chr(10), '<br>')}</p>"]
        for name, key in [("Input format", "input_format"), ("Output format", "output_format")]:
            parts.append(f"<h3>{name}</h3><p>{escape(q.get(key, '')).replace(chr(10), '<br>')}</p>")
        for index, sample in enumerate(q.get("samples", []), 1):
            parts.append(f"<h3>Example {index}</h3><pre style='background:#333333;padding:12px'>"
                         f"Input:\n{escape(sample.get('input', ''))}\n\nOutput:\n{escape(sample.get('output', ''))}</pre>")
        if q.get("constraints"):
            parts.append(f"<h3>Constraints</h3><p>{escape(q['constraints']).replace(chr(10), '<br>')}</p>")
        self.problem_text.setHtml("".join(parts))

        starter = q.get("starter_code", {})
        languages = [name for name in ["Java", "C", "Python"] if name in starter]
        self._loading_question = True
        self.language_combo.blockSignals(True)
        self.language_combo.clear()
        self.language_combo.addItems(languages)
        self.language_combo.setCurrentIndex(0)
        self.language_combo.blockSignals(False)
        self._loading_question = False
        self.editor.setEnabled(bool(languages))
        self.run_button.setEnabled(bool(languages))
        self.submit_button.setEnabled(bool(languages))
        self.dry_run_button.setEnabled(bool(languages))
        if languages:
            language = self.language_combo.currentText()
            self.highlighter.set_language(language)
            key = (str(q.get("id")), language)
            self._loading_question = True
            self._active_editor_key = key
            self.editor.setPlainText(self._drafts.get(key, starter[language]))
            self._loading_question = False

    def start_run(self, hidden: bool) -> None:
        if not self.current_question or self.worker and self.worker.isRunning():
            return
        language = self.language_combo.currentText()
        cases = self.current_question.get("hidden_tests", []) if hidden else self.current_question.get("samples", [])
        if not cases:
            QMessageBox.warning(self, "No tests", "This question does not contain tests for this action.")
            return
        if self._active_editor_key:
            self._drafts[self._active_editor_key] = self.editor.toPlainText()
        self.pending_question = dict(self.current_question)
        self.pending_language = language
        self.clear_results()
        self.run_button.setEnabled(False)
        self.submit_button.setEnabled(False)
        self.dry_run_button.setEnabled(False)
        self.question_combo.setEnabled(False)
        self.language_combo.setEnabled(False)
        for button in self.nav_buttons:
            button.setEnabled(False)
        self.result_heading.setText("Running hidden tests…" if hidden else "Running sample tests…")
        self.results_text.setPlainText("Please wait while your code runs locally.")
        self.worker = RunnerWorker(language, self.editor.toPlainText(), cases, hidden)
        self.worker.finished_with_results.connect(self.show_run_results)
        self.worker.start()

    def show_run_results(self, results: list[CaseResult], hidden: bool) -> None:
        question = self.pending_question
        language = self.pending_language
        passed = sum(1 for result in results if result.passed)
        total = len(results)
        self._case_results = results
        self._results_hidden = hidden
        self._result_cases = (question or {}).get("hidden_tests" if hidden else "samples", [])
        if hidden and question:
            save_attempt(question, language, passed, total)
            self.refresh_progress()
        if results and passed == total:
            verdict = "Accepted"
        elif any(result.timed_out for result in results):
            verdict = "Time Limit Exceeded"
        elif any(result.error for result in results):
            verdict = "Execution Error"
        else:
            verdict = "Wrong Answer"
        self.result_heading.setText(f"{verdict}  ·  {passed}/{total} {'hidden' if hidden else 'sample'} tests passed")
        self.result_heading.setProperty("verdict", "pass" if results and passed == total else "fail")
        self.result_heading.style().unpolish(self.result_heading)
        self.result_heading.style().polish(self.result_heading)
        self.case_tabs.blockSignals(True)
        while self.case_tabs.count():
            self.case_tabs.removeTab(0)
        for index, result in enumerate(results, 1):
            status = "Correct" if result.passed else "Time limit" if result.timed_out else "Error" if result.error else "Wrong"
            tab = self.case_tabs.addTab(f"{'✓' if result.passed else '✕'}  Case {index}")
            self.case_tabs.setTabToolTip(tab, status)
            self.case_tabs.setTabTextColor(tab, QColor("#45d483" if result.passed else "#ff6565"))
        selected = next((i for i, result in enumerate(results) if not result.passed), 0)
        self.case_tabs.setCurrentIndex(selected)
        self.case_tabs.blockSignals(False)
        self.show_case_result(selected)
        self.run_button.setEnabled(True)
        self.submit_button.setEnabled(True)
        self.dry_run_button.setEnabled(bool(self.current_question))
        self.question_combo.setEnabled(True)
        self.language_combo.setEnabled(True)
        for button in self.nav_buttons:
            button.setEnabled(True)
        if self._active_editor_key:
            self._drafts[self._active_editor_key] = self.editor.toPlainText()

    def clear_results(self) -> None:
        self._case_results = []
        self._result_cases = []
        while self.case_tabs.count():
            self.case_tabs.removeTab(0)
        self.result_heading.setText("Run your code to see results")
        self.result_heading.setProperty("verdict", "")
        self.result_heading.style().unpolish(self.result_heading)
        self.result_heading.style().polish(self.result_heading)
        self.results_text.setPlainText("Run samples to compare your output with the expected answer. Submit to check hidden cases.")

    def show_case_result(self, index: int) -> None:
        if not 0 <= index < len(self._case_results):
            return
        result = self._case_results[index]
        status = "Correct" if result.passed else "Time Limit Exceeded" if result.timed_out else "Execution Error" if result.error else "Wrong Answer"
        color = "#45d483" if result.passed else "#ff6565"
        parts = [f"<p style='color:{color};font-weight:600'>Case {index + 1} · {status}</p>"]
        if self._results_hidden:
            parts.append("<p>Hidden test inputs, output, and expected answers are kept private.</p>")
        else:
            case = self._result_cases[index] if index < len(self._result_cases) else {}
            fields = [("Input", case.get("input", ""), "#e5e5e5"),
                      ("Your output", result.actual, color),
                      ("Expected", case.get("output", ""), "#45d483")]
            if result.error:
                fields.append(("Error", result.error, "#ff6565"))
            for label, value, field_color in fields:
                parts.append(f"<p style='color:#b1b1b1;margin-top:8px;margin-bottom:5px'>{label}</p>"
                             f"<table width='100%' cellpadding='9' cellspacing='0' bgcolor='#333333'><tr><td>"
                             f"<pre style='color:{field_color};margin:0'>{escape(value) if value else '(empty)'}</pre></td></tr></table>")
        self.results_text.setHtml("".join(parts))

    def closeEvent(self, event) -> None:
        trace_worker = getattr(getattr(self, "dry_run_dialog", None), "worker", None)
        if any(worker and worker.isRunning() for worker in (self.worker, self.playground_worker, trace_worker)):
            QMessageBox.information(self, "Code running", "Wait for the current code run or check to finish before closing.")
            event.ignore()
            return
        super().closeEvent(event)

    def invalidate_package_preview(self) -> None:
        self.parsed_question = None
        self.save_question_button.setEnabled(False)
        self.parse_status.setText("Package changed · parse it to preview")
        self.preview_text.setText("Parse the current package before saving.")

    def load_example(self) -> None:
        example = resource_path("examples/sum_two_numbers.txt")
        try:
            self.package_editor.setPlainText(example.read_text(encoding="utf-8"))
            self.parse_status.setText("Example loaded · parse it to preview")
            self.save_question_button.setEnabled(False)
        except OSError as exc:
            QMessageBox.critical(self, "Example not available", str(exc))

    def parse_current_package(self) -> None:
        try:
            self.parsed_question = parse_package(self.package_editor.toPlainText())
        except PackageFormatError as exc:
            self.parsed_question = None
            self.parse_status.setText("Please fix the package format")
            self.preview_text.setText(str(exc))
            self.save_question_button.setEnabled(False)
            return
        question = self.parsed_question
        languages = ", ".join(question["starter_code"])
        self.preview_text.setText(
            f"{question['title']} · {question['difficulty']}\n"
            f"Topics: {', '.join(question['topics']) or 'None'}\n"
            f"{len(question['samples'])} visible samples · {len(question['hidden_tests'])} hidden tests\n"
            f"Starter code: {languages}\n\n{question['problem']}"
        )
        self.parse_status.setText("Package parsed successfully · review the summary, then save")
        self.save_question_button.setEnabled(True)

    def save_parsed_question(self) -> None:
        question = getattr(self, "parsed_question", None)
        if not question:
            return
        save_question(question)
        self.package_editor.clear()
        self.parsed_question = None
        self.save_question_button.setEnabled(False)
        self.parse_status.setText("Question saved to your local library")
        self.preview_text.setText("Saved. Your question is ready in Practice and My questions.")
        self.refresh_data()
        self.show_page(0)

    def copy_prompt(self) -> None:
        QApplication.clipboard().setText(format_prompt())
        self.parse_status.setText("Prompt copied to clipboard")

    def refresh_question_list(self) -> None:
        if not hasattr(self, "saved_question_list"):
            return
        self.questions = list_questions()
        selected_id = None
        current = self.saved_question_list.currentRow()
        if 0 <= current < self.saved_question_list.count():
            item = self.saved_question_list.item(current)
            selected_id = item.data(Qt.ItemDataRole.UserRole)
        self.saved_question_list.clear()
        for question in self.questions:
            item = QListWidgetItem(f"{question.get('title', 'Untitled')}\n{question.get('difficulty', 'Easy')} · {', '.join(question.get('topics', []))}")
            item.setData(Qt.ItemDataRole.UserRole, question.get("id"))
            self.saved_question_list.addItem(item)
            if question.get("id") == selected_id:
                self.saved_question_list.setCurrentItem(item)
        if not self.questions:
            self.saved_question_detail.setText("No saved questions yet. Use Add a question to paste a GPT package.")
            self.delete_question_button.setEnabled(False)
        else:
            self.delete_question_button.setEnabled(True)
            if self.saved_question_list.currentRow() < 0:
                self.saved_question_list.setCurrentRow(0)

    def show_saved_question(self, row: int) -> None:
        if not 0 <= row < self.saved_question_list.count():
            return
        question_id = self.saved_question_list.item(row).data(Qt.ItemDataRole.UserRole)
        question = next((item for item in self.questions if item.get("id") == question_id), None)
        if not question:
            return
        self.saved_question_detail.setText(
            f"{question.get('title', 'Untitled')}\n"
            f"{question.get('difficulty', 'Easy')} · {', '.join(question.get('topics', []))}\n\n"
            f"{question.get('problem', '')}\n\n"
            f"{len(question.get('samples', []))} visible sample tests\n"
            f"{len(question.get('hidden_tests', []))} hidden test cases\n"
            f"Starter code: {', '.join(question.get('starter_code', {}).keys())}"
        )

    def delete_selected_question(self) -> None:
        row = self.saved_question_list.currentRow()
        if not 0 <= row < self.saved_question_list.count():
            return
        item = self.saved_question_list.item(row)
        title = item.text().splitlines()[0]
        answer = QMessageBox.question(self, "Delete question", f"Delete ‘{title}’ from your local question library?")
        if answer != QMessageBox.StandardButton.Yes:
            return
        delete_question(str(item.data(Qt.ItemDataRole.UserRole)))
        self.refresh_data()

    def refresh_progress(self) -> None:
        if not hasattr(self, "attempt_table"):
            return
        attempts = list_attempts()
        passed_total = sum(int(item.get("passed", 0)) for item in attempts)
        tests_total = sum(int(item.get("total", 0)) for item in attempts)
        cleared = len({item.get("question_id") for item in attempts if item.get("total") and item.get("passed") == item.get("total")})
        self.metric_values["Submissions"].setText(str(len(attempts)))
        self.metric_values["Questions cleared"].setText(str(cleared))
        self.metric_values["Hidden tests passed"].setText(f"{passed_total}/{tests_total}")
        recent = list(reversed(attempts[-50:]))
        self.attempt_table.setRowCount(len(recent))
        for row, item in enumerate(recent):
            values = [
                item.get("title", ""),
                item.get("language", ""),
                f"{item.get('passed', 0)}/{item.get('total', 0)}",
                "Passed" if item.get("passed") == item.get("total") else "Keep practicing",
                item.get("created_at", "").replace("T", " ")[:16],
            ]
            for col, value in enumerate(values):
                self.attempt_table.setItem(row, col, QTableWidgetItem(str(value)))

    def refresh_tools(self) -> None:
        if not hasattr(self, "tools_status"):
            return
        status = tool_status()
        labels = []
        for name, path in status.items():
            if name == "javac":
                continue
            if path:
                labels.append(f"✓  {name}: available")
            else:
                labels.append(f"!  {name}: not found in PATH")
        javac = status.get("javac")
        labels.append(f"✓  javac: available" if javac else "!  javac: not found in PATH (install a JDK)")
        labels.append("\nPython runs offline. Java and C also work offline once their local tools are installed.")
        self.tools_status.setText("\n".join(labels))


def main() -> int:
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CodePracticeStudio.Desktop")
    app = QApplication(sys.argv)
    app.setApplicationName("CodePractice Studio")
    app.setFont(QFont("Segoe UI", 10))
    window = CodePracticeWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
