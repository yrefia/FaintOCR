"""Shared preview and conversation windows."""

import math
import re
import sys

from PySide6.QtCore import Qt, QPoint, QRect, QSize, QPropertyAnimation, QEasingCurve, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QPainter,
    QAbstractTextDocumentLayout,
    QPalette,
    QLinearGradient,
    QTextDocument,
    QTextCursor,
    QShortcut,
    QTextBlockFormat,
    QTextCharFormat,
)
from PySide6.QtWidgets import QWidget, QLabel, QLineEdit, QPushButton, QTextBrowser, QVBoxLayout, QHBoxLayout, QLayout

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
    def __init__(self, parent, passive=False):
        flags = Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
        if passive:
            flags |= Qt.WindowDoesNotAcceptFocus
        super().__init__(parent, flags)
        self.passive = passive
        self.accent = QColor()
        self.setAttribute(Qt.WA_TranslucentBackground)
        if passive:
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
        alpha = 240 if self.passive else 252
        for stop, color in enumerate(SHELL):
            fill.setColorAt(stop, rgba(color, alpha))
        painter.setBrush(fill)
        painter.setPen(rgba(self.accent, 145 if self.passive else 65))
        painter.drawRoundedRect(rect, 17, 17)
        tint = QLinearGradient(rect.topLeft(), rect.bottomRight())
        tint.setColorAt(0, rgba(self.accent, 30 if self.passive else 16))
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
        self.badge.setText(LABELS[item['category']] if item.get('metadata_pending') else '展开  ›')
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
        above, _ = card_space(anchor)
        self.move(card_position(self.size(), anchor, above))


GAP = 10


def card_space(anchor):
    """Both reading layers open on the same side of the selected text."""
    area = available(anchor)
    above = anchor.top() - GAP - area.top()
    below = area.bottom() - anchor.bottom() - GAP
    use_top = above >= min(330, below)
    return use_top, above if use_top else below


def card_position(card, anchor, above):
    y = anchor.top() - GAP - card.height() if above else anchor.bottom() + GAP + 1
    return clamp(card, anchor, anchor.center().x() - card.width() // 2, y)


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
    wide = False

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
            EntryWriter(cursor, self.window().accent, title=self.window().title.text()).render(text)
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


class EntryDocument(QTextDocument):
    def loadResource(self, kind, url):
        # Legacy Markdown must not load images from disk or the network.
        return None


class ReadingText(QWidget):
    """A single dictionary entry, with no scrolling viewport or hidden overflow."""

    def __init__(self, parent):
        super().__init__(parent)
        self.doc = EntryDocument(self)
        self.doc.setDocumentMargin(2)
        self.doc.setDefaultFont(QFont("Segoe UI", 11))
        self.wide = False
        self.setMinimumHeight(44)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def clear(self):
        self.doc.clear()

    def toPlainText(self):
        return self.doc.toPlainText()

    def measure(self, entry, width):
        wide = width >= 540
        if self.wide != wide or self.doc.isEmpty():
            self.wide = wide
            self.doc.clear()
            cursor = QTextCursor(self.doc)
            if isinstance(entry, dict):
                EntryWriter(cursor, self.window().accent, title=self.window().title.text(), wide=wide).render(entry)
            elif entry:
                cursor.insertMarkdown(entry, QTextDocument.MarkdownFeature.MarkdownNoHTML)
        self.doc.setTextWidth(width)
        self.update()
        return math.ceil(self.doc.size().height()) + 9

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setPen(QColor('#3b3d4e'))
        painter.drawLine(0, 0, self.width(), 0)
        size = self.doc.size()
        # Also cover very small screens, long model replies and intermediate frames.
        scale = min(1.0, self.width() / max(1, size.width()), max(1, self.height() - 8) / max(1, size.height()))
        painter.translate((self.width() - size.width() * scale) / 2, 7)
        painter.scale(scale, scale)
        context = QAbstractTextDocumentLayout.PaintContext()
        context.palette.setColor(QPalette.Text, QColor('#f5f6fa'))
        self.doc.documentLayout().draw(painter, context)
        painter.end()


class EntryCard(FloatingCard):
    dismissed = Signal()

    def __init__(self, parent, *, passive):
        super().__init__(parent, passive=passive)
        self.setCursor(Qt.ArrowCursor)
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
        if passive:
            self.log = ReadingText(self)
        else:
            self.log = Transcript(self)
            self.log.setOpenLinks(False)
            self.log.setOpenExternalLinks(False)
        self.box.addWidget(self.log, 3)
        self.status = plain(self)
        self.status.setStyleSheet('color:#c8c9de;font-size:13px;')
        QShortcut(Qt.Key_Escape, self, activated=self.dismissed.emit)
        self.slide = QPropertyAnimation(self, b'geometry', self)
        self.slide.setDuration(190)
        self.slide.setEasingCurve(QEasingCurve.OutCubic)

    def transition(self, dest, origin=None):
        if origin is not None and self.slide.state() == self.slide.State.Running and self.slide.endValue() == dest:
            return
        self.slide.stop()
        if origin is None or origin == dest:
            self.setGeometry(dest)
        else:
            frames = [(0.0, origin), (1.0, dest)]
            if self.passive and dest.width() > origin.width():
                # Widen first, then reveal the rest of the entry away from the text.
                middle = QRect(dest)
                middle.setHeight(round(origin.height() * 0.7 + dest.height() * 0.3))
                if dest.bottom() == origin.bottom():
                    middle.moveBottom(dest.bottom())
                frames.insert(1, (0.65, middle))
            self.slide.setKeyValues(frames)
            self.slide.start()

    def set_entry(self, item):
        fields = preview_fields(item)
        self.theme(item, fields)
        self.log.clear()
        self.status.hide()
        pos = grammar_label(fields.get('pos', '')) if item['category'] == 'word' else ''
        line = [LABELS[item['category']], pos, fields.get('zh')]
        if not fields:
            line.append(item['subtype'])
        self.meta.setText('  ·  '.join(filter(None, line)))
        self.meta.show()
        return fields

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


class DetailCard(EntryCard):
    """One complete contextual entry, anchored to the annotation."""

    retried = Signal()

    def __init__(self, parent):
        super().__init__(parent, passive=True)
        self.setWindowTitle('FaintOCR · 详解')
        self.box.setSizeConstraint(QLayout.SetNoConstraint)
        self.box.setContentsMargins(17, 12, 17, 14)
        self.box.setSpacing(5)
        self.box.addWidget(self.status)
        self.retry = QPushButton('重试')
        self.retry.clicked.connect(self.retried.emit)
        self.box.addWidget(self.retry, 0, Qt.AlignRight)
        self._anchor = None
        self._entry = None

    def hasHeightForWidth(self):
        # The layout still wraps text. Let the animation own the outer height:
        # Windows otherwise raises short frames to the full layout's minimum.
        return False

    def present(self, item, anchor, origin):
        self._entry = None
        fields = self.set_entry(item)
        self.meta.hide()
        # Retain the first layer until the stream supplies the corresponding fields.
        if item['category'] == 'grammar':
            self._preview = {'grammar': {'name': fields.get('pos'), 'rule': fields.get('zh')}}
        else:
            self._preview = {'sense': fields}
        self.retry.hide()
        if origin is None:
            above, _ = card_space(anchor)
            size = QSize(min(354, available(anchor).width()), 112)
            origin = QRect(card_position(size, anchor, above), size)
        self.place(anchor, origin)
        self.show()

    def place(self, anchor, origin=None):
        self._anchor = QRect(anchor)
        above, space = card_space(anchor)
        area = available(anchor)
        # Prefer width over extra lines, then use the roomier side of the mark.
        self.box.invalidate()
        for limit in (688, 840, area.width()):
            width = min(limit, area.width())
            content = self.log.measure(self._entry, width - 34)
            chrome = self.box.minimumHeightForWidth(width) - self.log.minimumHeight()
            height = max(146, chrome + content)
            if height <= space or width == area.width():
                break
        if height > space:
            top, bottom = anchor.top() - GAP - area.top(), area.bottom() - anchor.bottom() - GAP
            above, space = top >= bottom, max(top, bottom)
        size = QSize(width, min(height, max(space, 140)))
        self.transition(QRect(card_position(size, anchor, above), size), origin)

    def render(self, chat):
        entry = chat.answer or chat.partial or self._preview
        if not chat.answer and isinstance(chat.partial, dict):
            key = next(iter(self._preview))
            entry = {key: self._preview[key] | entry.get(key, {})}
        if self._entry != entry:
            self._entry = entry
            self.log.clear()
        notice = '' if chat.answer else chat.error or '正在生成详解…'
        self.status.setText(notice)
        self.status.setVisible(bool(notice))
        self.retry.setVisible(bool(chat.error and not chat.answer))
        self.place(self._anchor, self.geometry())


SUGGESTIONS = {
    'word': ('比较近义词', '补充常用搭配', '给我一道练习'),
    'phrase': ('讲解核心词', '换个表达方式', '给我一道练习'),
    'grammar': ('比较相似语法', '改写原句', '给我一道练习'),
    None: ('翻译这段英文', '分析句子结构', '找出常用表达'),
}


class DiscussionPanel(EntryCard):
    asked = Signal(str)
    suggested = Signal(str)

    def __init__(self, parent):
        super().__init__(parent, passive=False)
        self.setWindowTitle('FaintOCR · AI')
        self._stream_start = None
        self.box.addWidget(self.status)
        choices = QHBoxLayout()
        choices.setSpacing(6)
        self.suggestions = []
        for _ in range(3):
            button = QPushButton()
            button.setCursor(Qt.PointingHandCursor)
            button.setStyleSheet('font-size:13px;padding:6px 9px;')
            button.clicked.connect(lambda checked=False, b=button: self.suggested.emit(b.text()))
            choices.addWidget(button)
            self.suggestions.append(button)
        choices.addStretch()
        self.box.addLayout(choices)
        row = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setMaxLength(1000)
        self.send = QPushButton('发送')
        self.send.setCursor(Qt.PointingHandCursor)
        row.addWidget(self.input, 1)
        row.addWidget(self.send)
        self.box.addLayout(row)
        self.input.returnPressed.connect(self.submit)
        self.send.clicked.connect(self.submit)

    def submit(self):
        if self.send.isEnabled():
            self.asked.emit(self.input.text().strip() if self._detail_ready else '')

    def present(self, item, anchor, origin, offline, draft=''):
        self.general = item is None
        if self.general:
            self.accent = QColor('#b8afff')
            self.title.setText('英语学习')
            self.title.setStyleSheet('color:#cecce9;font:600 21px "Microsoft YaHei UI";')
            self.meta.hide()
            self.log.clear()
        else:
            self.set_entry(item)
        self.offline = offline
        self._detail_ready = self.general
        self._stream_start = None
        self._history_shown = False
        self.input.setText(draft)
        self.input.setReadOnly(offline)
        self.input.setPlaceholderText('离线演示' if offline else '输入问题…')
        self.log.setPlaceholderText(
            '离线示例不发送请求。' if offline else '可以围绕当前英文提问，或选择下方的学习方向。'
        )
        for button, text in zip(self.suggestions, SUGGESTIONS[None if self.general else item['category']]):
            button.setText(text)
        self.send.setStyleSheet(f'QPushButton:enabled {{background:{self.accent.name()};color:#141621;}}')
        self.place(anchor, origin)
        self.show()
        if not offline:
            self.input.setFocus(Qt.MouseFocusReason)

    def place(self, anchor, origin=None):
        self.slide.stop()
        area = available(anchor)
        shell = self.parentWidget().frameGeometry()
        width, height = min(600, area.width()), min(740, area.height())
        right = area.right() - shell.right() - 8
        left = shell.left() - area.left() - 8
        y = anchor.center().y() - height // 2
        minimum = max(490, self.minimumSizeHint().width())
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
        size = QSize(width, height)
        self.transition(QRect(clamp(size, anchor, x, y), size), origin)

    def render_chat(self, chat):
        if self._stream_start is not None:
            text = chat.partial if chat.pending or chat.error else chat.exchanges[-1][1]
            self.log.replace_answer(self._stream_start, text, follow=True)
            if not chat.pending:
                self._stream_start = None
                if not chat.error:
                    self._history_end = self.log.document().characterCount() - 1
            return
        if self._history_shown and not chat.question:
            return
        if self._history_shown:
            # Remove a failed turn before retrying it.
            self.log.replace_answer(self._history_end, '', follow=False)
        else:
            for question, answer in chat.exchanges:
                self.log.append_message(question, self.accent)
                self.log.append_message(answer)
            self._history_shown = True
        self._history_end = self.log.document().characterCount() - 1
        if chat.question:
            self.log.append_message(chat.question, self.accent)
            if chat.pending:
                self._stream_start = self.log.document().characterCount() - 1
            if chat.partial:
                self.log.append_message(chat.partial)
        if chat.question or chat.exchanges:
            self.log.moveCursor(QTextCursor.End)

    def render(self, chat):
        if not self._detail_ready:
            self.log.replace_answer(0, chat.answer or chat.partial, follow=False)
            self._detail_ready = bool(chat.answer)
        if self._detail_ready:
            self.render_chat(chat)
        progress = '正在生成回答…' if chat.question else '正在生成详解…'
        self.status.setText(chat.error or (progress if chat.pending else ''))
        self.status.setVisible(bool(self.status.text()))
        self.send.setText('重试' if chat.error and not chat.shortcut else '发送')
        ready = not self.offline and not chat.pending
        self.send.setEnabled(ready)
        for button in self.suggestions:
            button.setEnabled(ready and self._detail_ready)
        self.input.setEnabled(not (chat.pending and chat.question))
        if chat.question and not chat.shortcut:
            self.input.setText(chat.draft)
