"""Shared preview and conversation windows."""

import re
import sys

from PySide6.QtCore import Qt, QPoint, QRect, QPropertyAnimation, QEasingCurve, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QPainter,
    QLinearGradient,
    QTextDocument,
    QTextCursor,
    QShortcut,
    QTextBlockFormat,
    QTextCharFormat,
)
from PySide6.QtWidgets import QWidget, QLabel, QLineEdit, QPushButton, QTextBrowser, QVBoxLayout, QHBoxLayout

from .core import preview_fields
from .entries import EntryWriter, grammar_label
from .view import PALETTE, rgba

SHELL = ('#20222d', '#141621')
LABELS = {'word': '单词', 'phrase': '短语', 'grammar': '语法'}


def plain(parent):
    label = QLabel(parent)
    label.setTextFormat(Qt.PlainText)
    label.setWordWrap(True)
    return label


class FloatingCard(QWidget):
    def __init__(self, parent, preview=False):
        flags = Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
        if preview:
            flags |= Qt.WindowDoesNotAcceptFocus
        super().__init__(parent, flags)
        self.preview = preview
        self.accent = QColor()
        self.setAttribute(Qt.WA_TranslucentBackground)
        if preview:
            self.setAttribute(Qt.WA_ShowWithoutActivating)
            self.setCursor(Qt.PointingHandCursor)
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(19, 15, 19, 16)
        self.box.setSpacing(9)
        self.title = plain(self)

    def theme(self, item, fields):
        self.accent = QColor(*PALETTE[item['category']][:3])
        title = item['unit']
        if item['category'] == 'grammar':
            title = fields.get('pos', title)
        elif item['category'] == 'phrase':
            title = re.sub(r'<[^<>]+>', '…', title)
        self.title.setText(title if len(title) <= 100 else title[:99] + '…')
        self.title.setStyleSheet(f'color:{self.accent.name()};font:600 22px "Segoe UI";')
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = self.rect().adjusted(1, 1, -1, -1)
        fill = QLinearGradient(rect.topLeft(), rect.bottomRight())
        alpha = 240 if self.preview else 252
        for stop, color in enumerate(SHELL):
            fill.setColorAt(stop, rgba(color, alpha))
        painter.setBrush(fill)
        painter.setPen(rgba(self.accent, 145 if self.preview else 65))
        painter.drawRoundedRect(rect, 17, 17)
        tint = QLinearGradient(rect.topLeft(), rect.bottomRight())
        tint.setColorAt(0, rgba(self.accent, 30 if self.preview else 16))
        tint.setColorAt(0.85, rgba(self.accent, 0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(tint)
        painter.drawRoundedRect(rect, 17, 17)
        painter.end()


class Preview(FloatingCard):
    clicked = Signal()

    def __init__(self, parent):
        super().__init__(parent, True)
        self.setWindowTitle('FaintOCR · 速览')
        self.box.setSpacing(5)
        self.box.setContentsMargins(17, 12, 17, 14)
        self.badge = plain(self)
        self.badge.setWordWrap(False)
        row = QHBoxLayout()
        row.addWidget(self.title, 1)
        row.addWidget(self.badge)
        self.box.addLayout(row)
        self.meta = plain(self)
        self.meta.setStyleSheet('color:#c9cbdc;font:14px "Segoe UI";')
        self.body = plain(self)
        self.body.setStyleSheet('color:#f7f8ff;font:600 16px "Microsoft YaHei UI";')
        self.english = plain(self)
        self.english.setStyleSheet('color:#e1e3f1;font:15px "Segoe UI";')
        for label in (self.meta, self.body, self.english):
            self.box.addWidget(label)
        for label in self.findChildren(QLabel):
            label.setAttribute(Qt.WA_TransparentForMouseEvents)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
            return
        super().mouseReleaseEvent(event)

    def present(self, item, notice, anchor):
        fields = {} if notice else preview_fields(item)
        self.theme(item, fields)
        self.badge.setText(LABELS[item['category']] if item.get('metadata_pending') else '详解  ›')
        self.badge.setStyleSheet(f'color:{self.accent.name()};font:600 13px "Microsoft YaHei UI";padding:2px;')
        pos = grammar_label(fields.get('pos', '')) if item['category'] == 'word' else ''
        meta = ('美 ' + fields['ipa'] if fields.get('ipa') else '', pos)
        self.meta.setText('    ·    '.join(filter(None, meta)))
        self.body.setText(notice or fields.get('zh', ''))
        self.english.setText(fields.get('en', ''))
        for label in (self.meta, self.body, self.english):
            label.setVisible(bool(label.text()))
        self.setFixedWidth(min(354, available(anchor).width()))
        self.title.setText(
            self.title.fontMetrics().elidedText(self.title.text(), Qt.ElideRight, 2 * (self.width() - 94))
        )
        self.box.invalidate()
        self.setFixedHeight(self.box.heightForWidth(self.width()))
        self.place(anchor)
        self.show()

    def place(self, anchor):
        y = anchor.top() - self.height() - 14
        if y < available(anchor).top():
            y = anchor.bottom() + 14
        self.move(clamp(self, anchor, anchor.center().x() - self.width() // 2, y))


def available(anchor):
    screen = QGuiApplication.screenAt(anchor.center()) or QGuiApplication.primaryScreen()
    return screen.availableGeometry().adjusted(10, 10, -10, -10)


def clamp(widget, anchor, x, y):
    area = available(anchor)
    return QPoint(
        max(area.left(), min(x, area.right() + 1 - widget.width())),
        max(area.top(), min(y, area.bottom() + 1 - widget.height())),
    )


class Transcript(QTextBrowser):
    def loadResource(self, kind, url):
        # Model output is untrusted. Do not resolve local or remote Markdown images.
        return None

    def append_message(self, text, question_color=None):
        cursor = QTextCursor(self.document())
        cursor.movePosition(QTextCursor.End)
        block = QTextBlockFormat()
        if not self.document().isEmpty():
            block.setTopMargin(15)
            cursor.insertBlock(block, QTextCharFormat())
        if question_color:
            block.setAlignment(Qt.AlignRight)
            block.setLeftMargin(28)
            cursor.setBlockFormat(block)
            style = QTextCharFormat()
            style.setForeground(question_color)
            cursor.insertText('你  ·  ' + text, style)
        elif isinstance(text, dict):
            EntryWriter(cursor, self.window().accent).render(text)
        else:
            start = cursor.position()
            cursor.insertMarkdown(text, QTextDocument.MarkdownFeature.MarkdownNoHTML)
            self.style_entry(start)

    def style_entry(self, start):
        """Space out dictionary senses and tint leading Markdown labels."""
        block = self.document().findBlock(start)
        heading = QTextCharFormat()
        heading.setForeground(self.window().accent)
        while block.isValid():
            cursor = QTextCursor(block)
            paragraph = cursor.blockFormat()
            paragraph.setLineHeight(118, QTextBlockFormat.ProportionalHeight.value)
            if block.position():
                paragraph.setTopMargin(11)
            cursor.setBlockFormat(paragraph)
            first = block.begin().fragment()
            if first.isValid() and first.charFormat().fontWeight() >= QFont.DemiBold:
                cursor.setPosition(first.position() + first.length(), QTextCursor.KeepAnchor)
                cursor.mergeCharFormat(heading)
            block = block.next()

    def replace_answer(self, start, text, follow):
        """Replace only the active answer, preserving selection and reading position."""
        bar = self.verticalScrollBar()
        position = bar.value()
        selected = self.textCursor()
        anchor, end = selected.anchor(), selected.position()
        at_bottom = follow and position >= bar.maximum() - 2 and not selected.hasSelection()
        cursor = QTextCursor(self.document())
        cursor.setPosition(start)
        cursor.movePosition(QTextCursor.End, QTextCursor.KeepAnchor)
        cursor.removeSelectedText()
        if text:
            self.append_message(text)
        if anchor != end:
            limit = self.document().characterCount() - 1
            selected.setPosition(min(anchor, limit))
            selected.setPosition(min(end, limit), QTextCursor.KeepAnchor)
            self.setTextCursor(selected)
        bar.setValue(bar.maximum() if at_bottom else position)


class QuestionInput(QLineEdit):
    activated = Signal()

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        if event.button() == Qt.LeftButton:
            self.activated.emit()


class DiscussionPanel(FloatingCard):
    asked = Signal(str)
    dismissed = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('FaintOCR · 详解与追问')
        self._stream_start = None
        self.setStyleSheet("""
            QLabel, QTextBrowser, QLineEdit, QPushButton {color:#f5f6fa;font:15px "Microsoft YaHei UI";}
            QTextBrowser {font:16px "Segoe UI";background:transparent;border:0;border-top:1px solid #3b3d4e;
                          padding-top:7px;selection-background-color:#51437d;}
            QPushButton {background:#353747;border:0;border-radius:12px;padding:6px 12px;}
            QPushButton:hover {background:#47495c;}
            QPushButton:disabled {color:#9999ad;background:#323343;}
            QLineEdit {background:#292b3b;border:1px solid #494b62;border-radius:16px;padding:9px 12px;}
            QLineEdit:focus {border-color:#aaa2ff;}
            QScrollBar:vertical {background:transparent;width:6px;}
            QScrollBar::handle:vertical {background:#54556a;min-height:24px;border-radius:3px;}
            QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
        """)
        header = QHBoxLayout()
        header.addWidget(self.title, 1)
        close = QPushButton('×')
        close.setAccessibleName('关闭详解')
        close.setCursor(Qt.PointingHandCursor)
        close.setFixedSize(28, 28)
        close.setStyleSheet('font:20px "Segoe UI";padding:0;border-radius:14px;')
        close.clicked.connect(self.dismissed.emit)
        header.addWidget(close, 0, Qt.AlignTop)
        self.box.addLayout(header)
        self.meta = plain(self)
        self.meta.setStyleSheet('color:#cdd0e2;font:14px "Segoe UI";')
        self.box.addWidget(self.meta)
        self.log = Transcript(self)
        self.log.setOpenLinks(False)
        self.log.setOpenExternalLinks(False)
        self.box.addWidget(self.log, 3)
        self.ai = QWidget()
        chat_box = QVBoxLayout(self.ai)
        chat_box.setContentsMargins(0, 0, 0, 0)
        chat_box.setSpacing(5)
        chat_header = QHBoxLayout()
        self.chat_title = QLabel('AI 追问')
        self.fold = QPushButton('收起')
        self.fold.setCursor(Qt.PointingHandCursor)
        self.fold.setStyleSheet('font-size:13px;padding:3px 10px;')
        self.fold.clicked.connect(self.collapse_ai)
        chat_header.addWidget(self.chat_title, 1)
        chat_header.addWidget(self.fold)
        chat_box.addLayout(chat_header)
        self.chat_log = Transcript(self.ai)
        self.chat_log.setOpenLinks(False)
        self.chat_log.setOpenExternalLinks(False)
        self.chat_log.setMinimumHeight(44)
        chat_box.addWidget(self.chat_log, 1)
        self.box.addWidget(self.ai, 2)
        self.ai.hide()
        self.status = plain(self)
        self.status.setStyleSheet('color:#c8c9de;font-size:13px;')
        self.box.addWidget(self.status)
        row = QHBoxLayout()
        self.input = QuestionInput()
        self.input.setMaxLength(1000)
        self.input.activated.connect(self.expand_ai)
        self.input.textEdited.connect(self.expand_ai)
        self.send = QPushButton('发送')
        row.addWidget(self.input, 1)
        row.addWidget(self.send)
        self.box.addLayout(row)
        self.input.returnPressed.connect(self.submit)
        self.send.clicked.connect(self.submit)
        QShortcut(Qt.Key_Escape, self, activated=self.dismissed.emit)
        self.slide = QPropertyAnimation(self, b'geometry', self)
        self.slide.setDuration(210)
        self.slide.setEasingCurve(QEasingCurve.OutCubic)

    def submit(self):
        if self.send.isEnabled():
            self.asked.emit(self.input.text().strip() if self._detail_ready else '')

    def expand_ai(self):
        if not self.input.isHidden():
            self.ai.show()
            self.send.show()
            if not self.offline:
                self.input.setFocus(Qt.MouseFocusReason)

    def collapse_ai(self):
        self.ai.hide()
        self.send.setVisible(self._retry)
        self.input.clearFocus()

    def closeEvent(self, event):
        self.dismissed.emit()
        super().closeEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        # A tool window needs a native owner as well as a QObject parent.
        owner = self.parentWidget().windowHandle()
        if owner and self.windowHandle().transientParent() != owner:
            self.windowHandle().setTransientParent(owner)
        self.keep_above()

    def keep_above(self):
        if not self.isVisible():
            return
        self.raise_()
        if sys.platform == 'win32' and QGuiApplication.platformName() == 'windows':
            # Reassert HWND_TOPMOST without taking focus from the subtitle or editor.
            from ctypes import windll, c_void_p

            windll.user32.SetWindowPos(c_void_p(int(self.winId())), c_void_p(-1), 0, 0, 0, 0, 0x0013)

    def show_empty(self):
        self.accent = QColor('#cecce9')
        self.title.setText('选择学习元素')
        self.title.setStyleSheet('color:#cecce9;font:600 19px "Microsoft YaHei UI";')
        self.meta.clear()
        self.meta.hide()
        self.log.clear()
        self.log.append_message('点击字幕中的单词、表达或语法标注，查看详细解释。')
        self.status.hide()
        self.ai.hide()
        self.input.hide()
        self.send.hide()
        self.place(self.parentWidget().frameGeometry())
        self.show()

    def present(self, item, anchor, origin, offline, draft=''):
        fields = preview_fields(item)
        self.theme(item, fields)
        self._retry = False
        self.offline = offline
        self._detail_ready = False
        self._stream_start = None
        self.log.clear()
        self.chat_log.clear()
        self.ai.hide()
        self.input.setText(draft)
        self.input.setReadOnly(offline)
        self.input.setPlaceholderText('离线演示 · 查看 AI 面板' if offline else '向 AI 提问…')
        self.chat_title.setStyleSheet(f'color:{self.accent.name()};font-weight:600;')
        self.chat_log.setPlaceholderText(
            '离线示例不发送请求。联网标注后可继续提问。' if offline else '结合当前原句和详解，追问用法、搭配或例句。'
        )
        pos = grammar_label(fields.get('pos', '')) if item['category'] == 'word' else ''
        line = [LABELS[item['category']], pos, fields.get('zh')]
        if not fields:
            line.append(item['subtype'])
        self.meta.setText('  ·  '.join(filter(None, line)))
        self.meta.show()
        self.send.setStyleSheet(f'QPushButton:enabled {{background:{self.accent.name()};color:#141621;}}')
        self.input.show()
        self.send.hide()
        self.place(anchor, origin)
        self.show()

    def place(self, anchor, origin=None):
        self.slide.stop()
        area = available(anchor)
        shell = self.parentWidget().frameGeometry()
        width, height = min(432, area.width()), min(575, area.height())
        right = area.right() - shell.right() - 8
        left = shell.left() - area.left() - 8
        y = anchor.center().y() - height // 2
        minimum = max(310, self.minimumSizeHint().width())
        if right >= minimum:
            width = min(width, right)
            x = shell.right() + 8
        elif left >= minimum:
            width = min(width, left)
            x = shell.left() - width - 8
        else:
            # On narrow desktops keep the whole subtitle readable when possible.
            above, below = shell.top() - area.top(), area.bottom() - shell.bottom()
            x = area.right() - width + 1
            if max(above, below) >= 320:
                height = min(height, max(above, below))
                y = shell.top() - height if above >= below else shell.bottom() + 1
            elif anchor.center().x() > area.center().x():
                x = area.left()
        self.resize(width, height)
        dest = clamp(self, anchor, x, y)
        if origin is None:
            self.move(dest)
        else:
            self.slide.setStartValue(origin)
            self.slide.setEndValue(QRect(dest, self.size()))
            self.slide.start()

    def render_chat(self, chat):
        if self._stream_start is None:
            self.chat_log.clear()
            for question, answer in chat.exchanges:
                self.chat_log.append_message(question, self.accent)
                self.chat_log.append_message(answer)
            if chat.question:
                self.chat_log.append_message(chat.question, self.accent)
            if chat.pending:
                self._stream_start = self.chat_log.document().characterCount() - 1
            if chat.partial:
                self.chat_log.append_message(chat.partial)
            self.chat_log.moveCursor(QTextCursor.End)
        else:
            text = chat.partial if chat.pending or chat.error else chat.exchanges[-1][1]
            self.chat_log.replace_answer(self._stream_start, text, follow=True)
            if not chat.pending:
                self._stream_start = None

    def render(self, chat):
        if not self._detail_ready:
            self.log.replace_answer(0, chat.answer or chat.partial, follow=False)
            self._detail_ready = bool(chat.answer)
        if self._detail_ready:
            self.render_chat(chat)
        progress = '正在生成回答…' if chat.question else '正在生成详解…'
        self.status.setText(chat.error or (progress if chat.pending else ''))
        self.status.setVisible(bool(self.status.text()))
        self._retry = bool(chat.error)
        self.send.setText('重试' if self._retry else '发送')
        self.send.setVisible(not self.ai.isHidden() or self._retry)
        self.send.setEnabled(not self.offline and not chat.pending)
        self.input.setEnabled(not (chat.pending and chat.question))
        if chat.question:
            self.input.setText(chat.draft)
