"""Demo-only explanation windows and conversation state."""

from dataclasses import dataclass, field
import json
import sys

from PySide6.QtCore import Qt, QPoint, QRect, QPropertyAnimation, QEasingCurve, Signal
from PySide6.QtGui import (
    QColor,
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

from ia_learning_core.view import PALETTE, rgba

SHELL = ('#20222d', '#141621')
LABELS = {'word': '单词', 'phrase': '表达', 'grammar': '语法'}


@dataclass
class Conversation:
    answer: str = ''
    exchanges: list[tuple[str, str]] = field(default_factory=list)
    pending: bool = False
    question: str = ''
    error: str = ''

    def messages(self):
        if not self.answer:
            return []

        def assistant(text):
            return {'role': 'assistant', 'content': json.dumps({'explanation': text}, ensure_ascii=False)}

        messages = [assistant(self.answer)]
        for question, answer in self.exchanges[-5:]:
            messages.extend([{'role': 'user', 'content': question}, assistant(answer)])
        messages.append({'role': 'user', 'content': self.question})
        return messages

    def finish(self, text, success=True):
        self.pending = False
        self.error = '' if success else text
        if success:
            if self.question:
                self.exchanges.append((self.question, text))
            else:
                self.answer = text
            self.question = ''


def plain(parent):
    label = QLabel(parent)
    label.setTextFormat(Qt.PlainText)
    label.setWordWrap(True)
    return label


class FloatingCard(QWidget):
    def __init__(self, parent, preview=False):
        flags = Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
        if preview:
            flags |= Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus
        super().__init__(parent, flags)
        self.preview = preview
        self.accent = QColor()
        self.setAttribute(Qt.WA_TranslucentBackground)
        if preview:
            self.setAttribute(Qt.WA_ShowWithoutActivating)
            self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(19, 15, 19, 16)
        self.box.setSpacing(9)
        self.title = plain(self)

    def theme(self, item):
        self.accent = QColor(*PALETTE[item['category']][:3])
        self.title.setText(item['unit'])
        self.title.setStyleSheet(f'color:{self.accent.name()};font:600 19px "Segoe UI";')
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = self.rect().adjusted(1, 1, -1, -1)
        fill = QLinearGradient(rect.topLeft(), rect.bottomRight())
        alpha = 211 if self.preview else 252
        for stop, color in enumerate(SHELL):
            fill.setColorAt(stop, rgba(color, alpha))
        painter.setBrush(fill)
        painter.setPen(rgba(self.accent, 145 if self.preview else 65))
        painter.drawRoundedRect(rect, 17, 17)
        tint = QLinearGradient(rect.topLeft(), rect.bottomRight())
        tint.setColorAt(0, rgba(self.accent, 54 if self.preview else 16))
        tint.setColorAt(0.85, rgba(self.accent, 0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(tint)
        painter.drawRoundedRect(rect, 17, 17)
        painter.end()


class Preview(FloatingCard):
    def __init__(self, parent):
        super().__init__(parent, True)
        self.badge = plain(self)
        self.body = plain(self)
        self.body.setStyleSheet('color:#f5f6fa;font:15px "Microsoft YaHei UI";')
        row = QHBoxLayout()
        row.addWidget(self.title, 1)
        row.addWidget(self.badge)
        self.box.addLayout(row)
        self.box.addWidget(self.body)

    def present(self, item, text, anchor):
        self.theme(item)
        self.badge.setText(LABELS[item['category']])
        self.badge.setStyleSheet(
            f'color:{self.accent.name()};font:600 13px "Microsoft YaHei UI";'
            f'background:{rgba(self.accent, 30).name(QColor.HexArgb)};border-radius:8px;padding:3px 8px;'
        )
        screen = available(anchor)
        self.setFixedWidth(min(360, screen.width()))
        # The preview cannot scroll or accept input. Keep the full text in the inspector.
        self.title.setText(self.title.fontMetrics().elidedText(item['unit'], Qt.ElideRight, self.width() - 100))
        text = ' '.join(text.split())
        self.body.setText(text[:96] + '…' if len(text) > 96 else text)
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

    def append_text(self, text, question_color=None):
        cursor = self.textCursor()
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
        else:
            cursor.insertMarkdown(text, QTextDocument.MarkdownFeature.MarkdownNoHTML)


class DiscussionPanel(FloatingCard):
    asked = Signal(str)
    dismissed = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('FaintOCR · 语境详解')
        self.setStyleSheet("""
            QLabel, QTextBrowser, QLineEdit, QPushButton {color:#f5f6fa;font:15px "Microsoft YaHei UI";}
            QTextBrowser {background:transparent;border:none;selection-background-color:#51437d;}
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
        brand = QLabel('FaintOCR   /   语境详解')
        brand.setWordWrap(True)
        brand.setStyleSheet('font:600 14px "Microsoft YaHei UI";color:#cecce9;')
        header.addWidget(brand, 1)
        close = QPushButton('×')
        close.setAccessibleName('关闭详解')
        close.clicked.connect(self.dismissed.emit)
        header.addWidget(close)
        self.box.addLayout(header)
        self.box.addWidget(self.title)
        self.meta = plain(self)
        self.box.addWidget(self.meta)
        self.log = Transcript()
        self.log.setOpenLinks(False)
        self.log.setOpenExternalLinks(False)
        self.box.addWidget(self.log, 1)
        self.status = plain(self)
        self.status.setStyleSheet('color:#c8c9de;font-size:13px;')
        self.box.addWidget(self.status)
        row = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setMaxLength(1000)
        self.input.setPlaceholderText('围绕本句继续追问…')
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
            self.asked.emit(self.input.text().strip())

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
        self.meta.clear()
        self.log.clear()
        self.log.append_text('点击字幕中的单词、表达或语法标注，查看详细解释。')
        self.status.hide()
        self.input.hide()
        self.send.hide()
        self.place(self.parentWidget().frameGeometry())
        self.show()

    def present(self, item, anchor, origin, offline):
        self.theme(item)
        self.input.clear()
        self.meta.setText('  ·  '.join(filter(None, [LABELS[item['category']], item['subtype']])))
        self.meta.setStyleSheet(f'color:{self.accent.name()};font-size:13px;')
        self.send.setStyleSheet(f'QPushButton:enabled {{background:{self.accent.name()};color:#141621;}}')
        self.input.setVisible(not offline)
        self.send.setVisible(not offline)
        self.place(anchor, origin)
        self.show()

    def place(self, anchor, origin=None):
        self.slide.stop()
        area = available(anchor)
        shell = self.parentWidget().frameGeometry()
        width, height = min(390, area.width()), min(550, area.height())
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

    def render(self, chat, offline=False):
        self.log.clear()
        if chat.answer:
            self.log.append_text(chat.answer)
        for question, answer in chat.exchanges:
            self.log.append_text(question, self.accent)
            self.log.append_text(answer)
        if chat.question:
            self.log.append_text(chat.question, self.accent)
        self.status.setText(
            '离线示例 · 联网标注后可追问' if offline else chat.error or ('正在思考…' if chat.pending else '')
        )
        self.status.setVisible(bool(self.status.text()))
        self.send.setText('重试' if chat.error else '发送')
        self.send.setEnabled(not chat.pending)
        self.input.setEnabled(not chat.pending and bool(chat.answer))
        self.input.setText(chat.question if chat.error else '')
        self.log.moveCursor(QTextCursor.End if chat.exchanges or chat.question else QTextCursor.Start)
