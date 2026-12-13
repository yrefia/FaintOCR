"""Demo-only prompt editor with external-change and draft protection."""

from PySide6.QtWidgets import QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from ia_learning_core.core import PromptFile


def confirm_discard(parent, text):
    """True when the user agrees to drop unsaved prompt edits."""
    answer = QMessageBox.question(
        parent, '未保存提示词', text, QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Cancel
    )
    return answer == QMessageBox.Discard


class PromptEditor(QWidget):
    def __init__(self, path, parent=None):
        super().__init__(parent)
        self.file = PromptFile(path)
        self.disk = None
        layout = QVBoxLayout(self)
        self.path_label = QLabel(str(self.file.path))
        self.path_label.setWordWrap(True)
        layout.addWidget(self.path_label)
        self.editor = QPlainTextEdit()
        layout.addWidget(self.editor)
        row = QHBoxLayout()
        self.save_button = QPushButton('保存提示词')
        self.reload_button = QPushButton('重新加载')
        row.addWidget(self.save_button)
        row.addWidget(self.reload_button)
        layout.addLayout(row)
        self.note = QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.editor.textChanged.connect(self.mark_dirty)
        self.save_button.clicked.connect(self.save_prompt)
        self.reload_button.clicked.connect(self.reload_prompt)
        self.reload_prompt()

    def has_unsaved(self):
        return self.editor.toPlainText() != (self.disk or '')

    def mark_dirty(self):
        if self.disk is None:
            self.note.setText('提示词文件未加载；请修复文件后重新加载。')
        else:
            status = '未保存修改' if self.has_unsaved() else '已加载'
            self.note.setText(status + ' · 请求使用当前编辑内容。')

    def reload_prompt(self):
        if self.has_unsaved() and not confirm_discard(self, '重新加载会丢弃当前未保存修改，是否继续？'):
            return
        try:
            content = self.file.read()
        except (OSError, UnicodeError) as exc:
            self.note.setText(f'读取失败：{exc}')
            return
        self.disk = content
        self.editor.setPlainText(content)
        self.mark_dirty()

    def save_prompt(self):
        if self.disk is None:
            self.note.setText('请先成功加载提示词文件，再保存修改。')
            return
        content = self.editor.toPlainText()
        try:
            self.file.save(content, previous=self.disk)
        except (OSError, UnicodeError, ValueError) as exc:
            self.note.setText(f'保存失败：{exc}')
            return
        self.disk = content
        self.note.setText('已保存：' + str(self.file.path))
