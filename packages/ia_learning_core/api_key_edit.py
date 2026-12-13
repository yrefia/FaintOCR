from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLineEdit, QToolButton

from . import core


class ApiKeyEdit(QLineEdit):
    """Read-only credential display with an explicit reveal toggle."""

    def __init__(self, english=False):
        super().__init__()
        self.setEchoMode(QLineEdit.Password)
        self.setReadOnly(True)
        self.setAccessibleName('DeepSeek API Key')
        self.setMinimumSize(240, 34)
        self.setTextMargins(8, 0, 54, 0)
        self.visibility_button = QToolButton(self)
        self.visibility_button.setFocusPolicy(Qt.NoFocus)
        self.visibility_button.setCheckable(True)
        self.visibility_button.setAutoRaise(True)
        self.visibility_button.setCursor(Qt.PointingHandCursor)
        self.visibility_button.toggled.connect(self.set_key_visible)

        self.set_language(english)
        try:
            path = core.local_key_path()
            self.setText(core.load_deepseek_api_key(path if path.exists() else None))
        except ValueError as exc:
            self.setToolTip(str(exc))

    def hideEvent(self, event):
        self.visibility_button.setChecked(False)
        super().hideEvent(event)

    def set_key_visible(self, visible):
        position = self.cursorPosition()
        start = self.selectionStart()
        length = len(self.selectedText())
        self.setEchoMode(QLineEdit.Normal if visible else QLineEdit.Password)
        if start >= 0:
            self.setSelection(start + length, -length) if position == start else self.setSelection(start, length)
        else:
            self.setCursorPosition(position)
        self.set_language(self.english)

    def set_language(self, english):
        self.english = english
        visible = self.visibility_button.isChecked()
        self.setPlaceholderText('Check local configuration' if english else '请检查本地密钥配置')
        label = ('Hide' if visible else 'Show') if english else ('隐藏' if visible else '显示')
        self.visibility_button.setText(label)
        self.visibility_button.setToolTip(label + ' API Key')
        self.visibility_button.setAccessibleName(label + ' API Key')

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.visibility_button.setGeometry(self.width() - 50, 3, 46, self.height() - 6)
