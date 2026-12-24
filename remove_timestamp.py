#!/usr/bin/env python3
"""
Remove Timestamp
Strip timestamps from WebVTT (.vtt) and SubRip (.srt) subtitle files.

Double-click to open the GUI.
CLI: python remove_timestamp.py <file|folder> [output_folder]
"""

from __future__ import annotations

import html
import re
import sys
from pathlib import Path
from typing import List, Optional, Tuple


# ═══════════════════════════════════════════════════════════════════════════
#  Core processing logic
# ═══════════════════════════════════════════════════════════════════════════

_TIMESTAMP_LINE   = re.compile(r'^(?:\d+:)?\d{1,2}:\d{2}[.,]\d+\s*-->\s*(?:\d+:)?\d{1,2}:\d{2}[.,]\d+')
_INLINE_TIMESTAMP = re.compile(r'<(?:\d+:)?\d{1,2}:\d{2}[.,]\d+>')
_CUE_TAG          = re.compile(r'</?[a-zA-Z][^>]*>')
_CUE_NUMBER       = re.compile(r'^\d+$')
_VTT_BLOCK        = re.compile(r'^(NOTE|STYLE|REGION)\b')
_NBSP             = ' '


def _strip_inline(text: str) -> str:
    text = _INLINE_TIMESTAMP.sub('', text)
    text = _CUE_TAG.sub('', text)
    return html.unescape(text).strip()


def _deduplicate(lines: List[str]) -> List[str]:
    out: List[str] = []
    prev: Optional[str] = None
    for line in lines:
        if line != prev:
            out.append(line)
            prev = line
    return out


def _clean(content: str, vtt: bool) -> str:
    lines = [line.strip() for line in content.splitlines()]
    collected: List[str] = []
    in_block = vtt          # the VTT header block ends at the first blank line
    for i, line in enumerate(lines):
        if not line or line == _NBSP:
            in_block = False
            continue
        if _TIMESTAMP_LINE.match(line):
            in_block = False
            continue
        after_blank = i == 0 or not lines[i - 1]
        if vtt and after_blank and _VTT_BLOCK.match(line):
            in_block = True
        if in_block:
            continue
        # A cue identifier is the line right above the timing line; a number inside a cue is text.
        if i + 1 < len(lines) and _TIMESTAMP_LINE.match(lines[i + 1]) and (_CUE_NUMBER.match(line) or (vtt and after_blank)):
            continue
        cleaned = _strip_inline(line)
        if cleaned and cleaned != _NBSP:
            collected.append(cleaned)
    return '\n'.join(_deduplicate(collected))


def clean_vtt(content: str) -> str:
    return _clean(content, True)


def clean_srt(content: str) -> str:
    return _clean(content, False)


def _read(path: Path) -> str:
    data = path.read_bytes()
    if data[:2] in (b'\xff\xfe', b'\xfe\xff'):
        return data.decode('utf-16')
    try:
        return data.decode('utf-8-sig')
    except UnicodeDecodeError:
        return data.decode('latin-1')

def postprocess_text(text: str, join_lines: bool, add_breaks: bool) -> str:
    """Optional post-processing applied after timestamp removal."""
    if join_lines:
        # Collapse every newline into a single space, then tidy multiple spaces
        text = re.sub(r'\n+', ' ', text)
        text = re.sub(r'  +', ' ', text).strip()

    if add_breaks:
        # After . ? ! … (plus any trailing closing punctuation) insert a blank line
        text = re.sub(r'([.?!…][\'\")\]]*)\s+', r'\1\n\n', text)
        # Strip trailing whitespace that may have been left on each line
        text = '\n'.join(line.rstrip() for line in text.splitlines())

    return text


def process_file(input_path: Path,
                 output_path: Optional[Path] = None,
                 join_lines: bool = False,
                 add_breaks: bool = False) -> Tuple[bool, str]:
    suffix = input_path.suffix.lower()
    if suffix not in ('.vtt', '.srt'):
        return False, f"Skipped — unsupported format: {input_path.name}"
    try:
        content = _read(input_path)

        clean = clean_vtt(content) if suffix == '.vtt' else clean_srt(content)

        if join_lines or add_breaks:
            clean = postprocess_text(clean, join_lines, add_breaks)

        if output_path is None:
            output_path = input_path.with_suffix('.txt')
        output_path.write_text(clean, encoding='utf-8')

        n = clean.count('\n') + 1 if clean else 0
        return True, f"  {input_path.name}  →  {output_path.name}  ({n} lines)"
    except Exception as exc:
        return False, f"  ERROR  {input_path.name}: {exc}"


# ═══════════════════════════════════════════════════════════════════════════
#  GUI  (PyQt5)
# ═══════════════════════════════════════════════════════════════════════════

def run_gui() -> None:
    import os

    # Must be set before QApplication is created so Qt picks up the OS
    # display-scaling factor — otherwise the window renders tiny on
    # high-DPI monitors (125%/150%/200% scaling on Windows).
    os.environ.setdefault('QT_ENABLE_HIGHDPI_SCALING', '1')
    os.environ.setdefault('QT_AUTO_SCREEN_SCALE_FACTOR', '1')

    from PyQt5.QtCore import Qt, QThread, pyqtSignal
    from PyQt5.QtGui import QFont
    from PyQt5.QtWidgets import (
        QApplication, QMainWindow, QWidget,
        QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
        QPushButton, QTextEdit, QFileDialog,
        QFrame, QSizePolicy, QMessageBox,
        QCheckBox, QGroupBox,
    )

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    if hasattr(QApplication, 'setHighDpiScaleFactorRoundingPolicy') \
            and hasattr(Qt, 'HighDpiScaleFactorRoundingPolicy'):
        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)

    # ── Worker thread ─────────────────────────────────────────────────────────
    class Worker(QThread):
        log_line = pyqtSignal(str, str)   # message, kind
        finished = pyqtSignal()

        def __init__(self, input_path: Path, output_dir: Optional[Path],
                     join_lines: bool, add_breaks: bool):
            super().__init__()
            self.input_path = input_path
            self.output_dir = output_dir
            self.join_lines = join_lines
            self.add_breaks = add_breaks

        def run(self):
            try:
                if self.output_dir:
                    self.output_dir.mkdir(parents=True, exist_ok=True)

                kw = dict(join_lines=self.join_lines, add_breaks=self.add_breaks)

                if self.input_path.is_dir():
                    files = (sorted(self.input_path.glob('*.vtt'))
                             + sorted(self.input_path.glob('*.srt')))
                    if not files:
                        self.log_line.emit(
                            f"No .vtt or .srt files found in: {self.input_path}", "error")
                        return
                    self.log_line.emit(
                        f"Found {len(files)} file(s) in: {self.input_path}\n", "info")
                    ok = 0
                    for f in files:
                        out = ((self.output_dir / f.with_suffix('.txt').name)
                               if self.output_dir else None)
                        success, msg = process_file(f, out, **kw)
                        self.log_line.emit(msg, "ok" if success else "error")
                        if success:
                            ok += 1
                    self.log_line.emit(
                        f"\nDone — {ok} / {len(files)} file(s) converted.", "info")
                else:
                    out = ((self.output_dir / self.input_path.with_suffix('.txt').name)
                           if self.output_dir else None)
                    success, msg = process_file(self.input_path, out, **kw)
                    self.log_line.emit(msg, "ok" if success else "error")
                    if success:
                        self.log_line.emit("\nDone.", "info")
            finally:
                self.finished.emit()

    # ── Drag-and-drop line edit ───────────────────────────────────────────────
    class DropEdit(QLineEdit):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self.setAcceptDrops(True)

        def dragEnterEvent(self, e):
            if e.mimeData().hasUrls():
                e.acceptProposedAction()
            else:
                super().dragEnterEvent(e)

        def dropEvent(self, e):
            urls = e.mimeData().urls()
            if urls:
                self.setText(urls[0].toLocalFile())
                e.acceptProposedAction()

    # ── Main window ───────────────────────────────────────────────────────────
    class Window(QMainWindow):
        def __init__(self):
            super().__init__()
            self.setWindowTitle("Remove Timestamp")
            self.setMinimumSize(680, 540)
            self.resize(820, 640)
            self._worker: Optional[Worker] = None
            self._apply_style()
            self._build()
            self._center()

        def _center(self):
            geo = self.geometry()
            sc = QApplication.primaryScreen().geometry()
            self.move((sc.width() - geo.width()) // 2,
                      (sc.height() - geo.height()) // 2)

        def _apply_style(self):
            self.setStyleSheet("""
                QMainWindow, QWidget { background: #f4f4f5; }

                QLabel#title {
                    font-size: 19px;
                    font-weight: bold;
                    color: #111827;
                }
                QLabel#subtitle {
                    font-size: 12px;
                    color: #6b7280;
                }
                QLabel.sec {
                    font-size: 12px;
                    font-weight: bold;
                    color: #374151;
                }

                QLineEdit {
                    background: white;
                    border: 1px solid #d1d5db;
                    border-radius: 5px;
                    padding: 8px 10px;
                    font-size: 12px;
                    color: #111827;
                }
                QLineEdit:focus { border-color: #2563eb; }

                QPushButton {
                    background: white;
                    border: 1px solid #d1d5db;
                    border-radius: 5px;
                    padding: 7px 16px;
                    font-size: 12px;
                    color: #374151;
                }
                QPushButton:hover   { background: #f9fafb; border-color: #9ca3af; }
                QPushButton:pressed { background: #f3f4f6; }

                QPushButton#convert {
                    background: #2563eb;
                    color: white;
                    border: none;
                    border-radius: 5px;
                    padding: 10px 34px;
                    font-size: 14px;
                    font-weight: bold;
                }
                QPushButton#convert:hover    { background: #1d4ed8; }
                QPushButton#convert:pressed  { background: #1e40af; }
                QPushButton#convert:disabled { background: #93c5fd; color: #e0f0ff; }

                QTextEdit {
                    background: white;
                    border: 1px solid #d1d5db;
                    border-radius: 5px;
                    font-family: Consolas, "Courier New", monospace;
                    font-size: 11.5px;
                    color: #111827;
                    padding: 6px;
                }

                QFrame#hr { color: #e5e7eb; }

                QGroupBox {
                    font-weight: bold;
                    font-size: 11px;
                    color: #374151;
                    border: 1px solid #d1d5db;
                    border-radius: 6px;
                    margin-top: 6px;
                    padding-top: 6px;
                    background: white;
                }
                QGroupBox::title {
                    subcontrol-origin: margin;
                    left: 10px;
                    padding: 0 4px;
                    background: white;
                }

                QCheckBox {
                    font-size: 12px;
                    color: #374151;
                    spacing: 6px;
                }
                QCheckBox::indicator {
                    width: 17px;
                    height: 17px;
                    border: 1px solid #9ca3af;
                    border-radius: 3px;
                    background: white;
                }
                QCheckBox::indicator:checked {
                    background: #2563eb;
                    border-color: #2563eb;
                    image: none;
                }
                QCheckBox::indicator:hover { border-color: #2563eb; }
            """)

        def _sec(self, text: str) -> QLabel:
            lbl = QLabel(text)
            lbl.setProperty("class", "sec")
            lbl.setStyleSheet("font-weight: bold; color: #374151; font-size: 11px;")
            return lbl

        def _build(self):
            root = QWidget()
            self.setCentralWidget(root)
            vbox = QVBoxLayout(root)
            vbox.setContentsMargins(22, 20, 22, 20)
            vbox.setSpacing(10)

            # Header
            title = QLabel("Remove Timestamp")
            title.setObjectName("title")
            vbox.addWidget(title)

            sub = QLabel("Strip timestamps from  .vtt  and  .srt  subtitle / caption files")
            sub.setObjectName("subtitle")
            vbox.addWidget(sub)

            vbox.addWidget(self._hr())

            # Input row
            vbox.addWidget(self._sec("Input — file or folder    (drag & drop supported)"))
            in_row = QHBoxLayout()
            self.input_edit = DropEdit(placeholderText="Select or drag a .vtt / .srt file, or a folder …")
            in_row.addWidget(self.input_edit)
            b_file = QPushButton("File…");   b_file.setFixedWidth(62)
            b_fold = QPushButton("Folder…"); b_fold.setFixedWidth(72)
            b_file.clicked.connect(self._browse_file)
            b_fold.clicked.connect(self._browse_folder_in)
            in_row.addWidget(b_file)
            in_row.addWidget(b_fold)
            vbox.addLayout(in_row)

            # Output row
            vbox.addWidget(
                self._sec("Output folder    (optional — leave blank to save next to each input file)"))
            out_row = QHBoxLayout()
            self.output_edit = DropEdit(
                placeholderText="Leave blank → .txt saved beside each input file")
            out_row.addWidget(self.output_edit)
            b_out = QPushButton("Browse…"); b_out.setFixedWidth(80)
            b_out.clicked.connect(self._browse_folder_out)
            out_row.addWidget(b_out)
            vbox.addLayout(out_row)

            # ── Post-processing options ───────────────────────────────────────
            grp = QGroupBox("Post-processing")
            grp_layout = QVBoxLayout(grp)
            grp_layout.setContentsMargins(12, 8, 12, 10)
            grp_layout.setSpacing(6)

            self.chk_join = QCheckBox(
                "Join continuation lines  —  remove subtitle soft line breaks "
                "(treats each \\n as a space)")
            self.chk_join.setChecked(True)
            grp_layout.addWidget(self.chk_join)

            self.chk_break = QCheckBox(
                "Add paragraph break after  .  ?  !  …  "
                "(inserts a blank line after every sentence-ending punctuation)")
            self.chk_break.setChecked(True)
            grp_layout.addWidget(self.chk_break)

            vbox.addWidget(grp)

            vbox.addWidget(self._hr())

            # Action buttons
            btn_row = QHBoxLayout()
            self.convert_btn = QPushButton("Convert")
            self.convert_btn.setObjectName("convert")
            self.convert_btn.clicked.connect(self._run)
            btn_row.addWidget(self.convert_btn)

            clear_btn = QPushButton("Clear log")
            clear_btn.clicked.connect(self._clear_log)
            btn_row.addWidget(clear_btn)
            btn_row.addStretch()
            vbox.addLayout(btn_row)

            # Log
            vbox.addWidget(self._sec("Log"))
            self.log_box = QTextEdit(readOnly=True)
            self.log_box.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            vbox.addWidget(self.log_box, 1)

        def _hr(self) -> QFrame:
            f = QFrame(objectName="hr")
            f.setFrameShape(QFrame.HLine)
            f.setFixedHeight(1)
            return f

        # ── Browse slots ──────────────────────────────────────────────────────
        def _browse_file(self):
            p, _ = QFileDialog.getOpenFileName(
                self, "Select subtitle file", "",
                "Subtitle files (*.vtt *.srt);;All files (*.*)")
            if p:
                self.input_edit.setText(p)

        def _browse_folder_in(self):
            p = QFileDialog.getExistingDirectory(
                self, "Select folder containing subtitle files")
            if p:
                self.input_edit.setText(p)

        def _browse_folder_out(self):
            p = QFileDialog.getExistingDirectory(self, "Select output folder")
            if p:
                self.output_edit.setText(p)

        # ── Log helpers ───────────────────────────────────────────────────────
        def _append_log(self, msg: str, kind: str):
            color = {"ok": "#15803d", "error": "#b91c1c", "info": "#1d4ed8"}.get(kind, "#111827")
            # html-escape the message so < > in filenames don't break rich text
            safe = (msg.replace("&", "&amp;")
                       .replace("<", "&lt;")
                       .replace(">", "&gt;"))
            self.log_box.append(
                f'<span style="color:{color}; font-family:Consolas,monospace;">'
                f'{safe}</span>')

        def _clear_log(self):
            self.log_box.clear()

        # ── Run ───────────────────────────────────────────────────────────────
        def _run(self):
            input_str = self.input_edit.text().strip()
            if not input_str:
                QMessageBox.warning(self, "No input",
                                    "Please select an input file or folder.")
                return
            input_path = Path(input_str)
            if not input_path.exists():
                QMessageBox.critical(self, "Not found",
                                     f"Path not found:\n{input_path}")
                return

            out_str = self.output_edit.text().strip()
            output_dir = Path(out_str) if out_str else None

            join_lines = self.chk_join.isChecked()
            add_breaks = self.chk_break.isChecked()

            self._clear_log()
            self.convert_btn.setEnabled(False)

            self._worker = Worker(input_path, output_dir, join_lines, add_breaks)
            self._worker.log_line.connect(self._append_log)
            self._worker.finished.connect(
                lambda: self.convert_btn.setEnabled(True))
            self._worker.start()

    # ── launch ────────────────────────────────────────────────────────────────
    app = QApplication(sys.argv)
    app.setFont(QFont("Segoe UI", 11))
    win = Window()
    win.show()
    sys.exit(app.exec_())


# ═══════════════════════════════════════════════════════════════════════════
#  CLI fallback
# ═══════════════════════════════════════════════════════════════════════════

def run_cli() -> None:
    if sys.argv[1] in ('-h', '--help'):
        print(__doc__)
        return

    input_path = Path(sys.argv[1])
    output_arg = Path(sys.argv[2]) if len(sys.argv) > 2 else None

    if not input_path.exists():
        print(f"Error: '{input_path}' not found.")
        sys.exit(1)

    if input_path.is_dir():
        files = sorted(input_path.glob('*.vtt')) + sorted(input_path.glob('*.srt'))
        if not files:
            print(f"No .vtt or .srt files found in '{input_path}'"); sys.exit(1)
        if output_arg:
            output_arg.mkdir(parents=True, exist_ok=True)
        print(f"Processing {len(files)} file(s) …")
        ok = 0
        for f in files:
            out = (output_arg / f.with_suffix('.txt').name) if output_arg else None
            success, msg = process_file(f, out)
            print(("✓" if success else "✗") + msg)
            if success:
                ok += 1
        print(f"\nDone. {ok}/{len(files)} converted.")
    else:
        success, msg = process_file(input_path, output_arg)
        print(("✓" if success else "✗") + msg)


# ═══════════════════════════════════════════════════════════════════════════

if __name__ == '__main__':
    if len(sys.argv) > 1:
        run_cli()
    else:
        run_gui()
