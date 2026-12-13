"""Learning annotation application entry point."""

from pathlib import Path
import importlib.util
import sys
import json
import time

# 已安装（含 pip install -e .）时直接使用安装的包；未安装时才回退到仓库内 packages/。
if importlib.util.find_spec('ia_learning_core') is None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'packages'))
from ia_learning_core import core, prompt_path
from ia_learning_core.view import AnnotatedTextView, rgba
from ia_learning_core.core import (
    CATEGORIES,
    AnnotationError,
    PromptFile,
    compose_annotation_payload,
    compose_explanation_payload,
    format_request,
    utf16_offsets,
)

# runpy 与测试不会把入口所在目录加入 sys.path，示例数据模块需要显式加入。
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_data import SAMPLE, DEMO, DEMO_EXPLANATIONS, DEMO_EXAMPLES
from explanations import Conversation, Preview, DiscussionPanel, SHELL
from PySide6.QtCore import Qt, QRectF, QPointF, QTimer, Signal, QEvent
from PySide6.QtGui import QColor, QShortcut, QPainter, QPen, QLinearGradient, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QPlainTextEdit,
    QLineEdit,
    QPushButton,
    QLabel,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QTextEdit,
    QTabWidget,
    QCheckBox,
    QComboBox,
    QMessageBox,
    QToolButton,
)

DEMO_TITLE = 'FaintOCR Demo 6.1.1'


class ApiKeyEdit(QLineEdit):
    """Native password editing with an explicit reveal toggle."""

    def __init__(self):
        super().__init__()
        self.setEchoMode(QLineEdit.Password)
        self.setPlaceholderText('请输入 API Key')
        self.setAccessibleName('DeepSeek API Key')
        self.setMinimumSize(240, 34)
        self.setTextMargins(8, 0, 54, 0)
        self.visibility_button = QToolButton(self)
        self.visibility_button.setText('显示')
        self.visibility_button.setAccessibleName('显示 API Key')
        self.visibility_button.setToolTip('显示 API Key')
        self.visibility_button.setCheckable(True)
        self.visibility_button.setAutoRaise(True)
        self.visibility_button.setCursor(Qt.PointingHandCursor)
        self.visibility_button.toggled.connect(self.set_key_visible)

    def set_key_visible(self, visible):
        position = self.cursorPosition()
        start = self.selectionStart()
        length = len(self.selectedText())
        self.setEchoMode(QLineEdit.Normal if visible else QLineEdit.Password)
        if start >= 0:
            self.setSelection(start + length, -length) if position == start else self.setSelection(start, length)
        else:
            self.setCursorPosition(position)
        label = '隐藏' if visible else '显示'
        self.visibility_button.setText(label)
        self.visibility_button.setToolTip(label + ' API Key')
        self.visibility_button.setAccessibleName(label + ' API Key')

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.visibility_button.setGeometry(self.width() - 50, 3, 46, self.height() - 6)


class SubtitleView(AnnotatedTextView):
    """Remember the clicked fragment of wrapped or discontinuous annotations."""

    scrolled = Signal()
    double_clicked = Signal(int)
    fragment = 0

    def mousePressEvent(self, event):
        number = self.target_at(event.position())
        if number is not None:
            self.fragment = next(
                i for i, r in enumerate(self.rects[number]) if self.displayed_rect(r).contains(event.position())
            )
            if event.button() == Qt.LeftButton:
                if event.type() == QEvent.MouseButtonDblClick:
                    self.double_clicked.emit(number)
                else:
                    self.annotation_clicked.emit(number)
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        # Qt delivers the second press as a double-click event.
        self.mousePressEvent(event)

    def wheelEvent(self, event):
        super().wheelEvent(event)
        self.scrolled.emit()


class SubtitleWindow(QWidget):
    """Demo-owned floating shell. Shared view owns only annotated text rendering."""

    selected = Signal(int, bool)
    dismissed = Signal()
    visibility_changed = Signal(bool)

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle(f'{DEMO_TITLE} · 字幕')
        self.resize(980, 180)
        self.drag_origin = None
        self.dragged = False
        self.current = None
        self.last_key = None
        self.waiting_detail = False
        self.preview = Preview(self)
        self.panel = DiscussionPanel(self)
        self.panel.dismissed.connect(self.dismiss)
        QShortcut(Qt.Key_Escape, self, activated=self.dismiss)
        self.view = SubtitleView(self)
        self.panel_button = QToolButton(self)
        self.panel_button.setCheckable(True)
        self.panel_button.setText('详解')
        self.panel_button.setToolTip('打开或收起语境详解')
        self.panel_button.setCursor(Qt.PointingHandCursor)
        self.panel_button.setStyleSheet("""
            QToolButton {color:#dbdbef; background:#333647; border:1px solid #515468;
                         border-radius:10px; font:12px "Microsoft YaHei UI";}
            QToolButton:hover {background:#45495f;}
            QToolButton:checked {background:#cecce9;color:#141621;}
        """)
        self.panel_button.clicked.connect(self.toggle_panel)
        self.view.scrolled.connect(self.reposition)
        self.view.annotation_clicked.connect(lambda number: self.selected.emit(number, False))
        self.view.double_clicked.connect(lambda number: self.selected.emit(number, True))
        self.view.blank_pressed.connect(self.start_drag)
        self.view.blank_moved.connect(self.drag_to)
        self.view.blank_released.connect(self.finish_drag)
        self.position_children()

    @property
    def source(self):
        return self.view.source

    @property
    def items(self):
        return self.view.items

    def showEvent(self, event):
        super().showEvent(event)
        self.visibility_changed.emit(True)

    def hideEvent(self, event):
        self.dismiss()
        super().hideEvent(event)
        self.visibility_changed.emit(False)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.ActivationChange and self.isActiveWindow() and hasattr(self, 'panel'):
            self.panel.keep_above()

    def toggle_panel(self, checked):
        if not checked:
            self.dismiss()
            return
        number = self.current
        if number is None and self.last_key is not None:
            number = next(
                (
                    i
                    for i, item in enumerate(self.items)
                    if core.annotation_key(item) == self.last_key and self.view.rects[i]
                ),
                None,
            )
        if number is not None:
            self.selected.emit(number, True)
            self.panel_button.setChecked(self.panel.isVisible())
        else:
            self.panel.show_empty()

    def set_content(self, source, items, enabled=None):
        # Remap before geometry changes can synchronously trigger resize/move events.
        previous_anchor = self.anchor()
        old = self.items[self.current] if self.current is not None else None
        if old is not None:
            key = core.annotation_key(old)
            number = next((i for i, item in enumerate(items) if core.annotation_key(item) == key), None)
            if number is None or source != self.source or (enabled is not None and old['category'] not in enabled):
                self.dismiss()
            elif not old.get('metadata_pending') and items[number]['annotation'] != old['annotation']:
                self.dismiss()
            else:
                self.current = number
        scroll = self.view.scroll if source == self.source else 0
        self.view.set_content(source, items, enabled)
        self.view.scroll = min(scroll, max(0, self.view.content_height - self.view.text_area().height()))
        screen = self.screen().availableGeometry()
        self.resize(
            self.width(),
            max(self.height(), min(max(180, int(self.view.content_height + 66)), int(screen.height() * 0.6))),
        )
        # A metadata-only snapshot must not interrupt the panel's opening animation.
        if previous_anchor != self.anchor():
            self.reposition()
        self.update()

    def dismiss(self):
        self.current = None
        self.waiting_detail = False
        self.panel_button.setChecked(False)
        self.preview.hide()
        self.panel.slide.stop()
        self.panel.hide()
        self.dismissed.emit()

    def anchor(self):
        if self.current is None or not 0 <= self.current < len(self.view.rects):
            return None
        rects = self.view.rects[self.current]
        if not rects:
            return None
        rect = self.view.displayed_rect(rects[min(self.view.fragment, len(rects) - 1)])
        visible = rect.intersected(self.view.text_area()).toAlignedRect()
        if visible.isEmpty():
            return None
        visible.moveTopLeft(self.view.mapToGlobal(visible.topLeft()))
        return visible

    def reposition(self):
        anchor = self.anchor()
        if self.panel.isVisible():
            self.panel.place(anchor if anchor is not None else self.frameGeometry())
        elif anchor is None and self.current is not None:
            self.dismiss()
        elif self.preview.isVisible():
            self.preview.place(anchor)

    def moveEvent(self, event):
        super().moveEvent(event)
        self.reposition()

    def closeEvent(self, event):
        self.view.focus(None)
        super().closeEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        body = QRectF(12, 10, self.width() - 24, self.height() - 24)
        p.setOpacity(0.8)
        p.setPen(Qt.NoPen)
        p.setBrush(rgba('#060815', 28))
        p.drawRoundedRect(body.adjusted(-1, 2, 1, 4), 23, 23)
        gradient = QLinearGradient(body.topLeft(), body.bottomRight())
        gradient.setColorAt(0, rgba(SHELL[0], 248))
        gradient.setColorAt(1, rgba(SHELL[1], 248))
        p.setBrush(gradient)
        p.setPen(QPen(rgba('#ffffff', 28), 1))
        p.drawRoundedRect(body, 22, 22)
        p.end()

    def position_children(self):
        if not hasattr(self, 'view'):
            return
        self.view.setGeometry(self.rect())
        self.panel_button.setGeometry(self.width() - 86, self.height() - 41, 56, 23)
        self.reposition()

    def resizeEvent(self, event):
        self.position_children()
        super().resizeEvent(event)

    def start_drag(self, global_position):
        self.dragged = False
        self.drag_origin = global_position - QPointF(self.pos())

    def drag_to(self, global_position):
        if self.drag_origin is not None:
            self.dragged = True
            self.move((global_position - self.drag_origin).toPoint())

    def finish_drag(self):
        if not self.dragged:
            self.dismiss()
        self.drag_origin = None


def confirm_discard(parent, text):
    """True when the user agrees to drop unsaved prompt edits."""
    answer = QMessageBox.question(
        parent, '未保存提示词', text, QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Cancel
    )
    return answer == QMessageBox.Discard


def range_cursor(editor, offsets, start, end):
    """QTextCursor over Python indices [start, end) of the editor text; offsets come from utf16_offsets."""
    cursor = editor.textCursor()
    cursor.setPosition(offsets[start])
    cursor.setPosition(offsets[end], QTextCursor.KeepAnchor)
    return cursor


def select_range(editor, start, end):
    editor.setTextCursor(range_cursor(editor, utf16_offsets(editor.toPlainText()), start, end))
    editor.setFocus()
    editor.ensureCursorVisible()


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


class AnnotationWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f'{DEMO_TITLE} · 学习元素标注')
        self.resize(1120, 760)
        self.source, self.items = '', []
        # 最近一次渲染所用的返回 JSON 及其位置索引，用于判断编辑区是否已改动。
        self.rendered_raw, self.rendered_locations = None, {}
        self.core = core.LearningCore()
        self.offline = False
        self.busy = False
        self.request_history = []
        self.subtitle = SubtitleWindow()
        self.subtitle.selected.connect(self.select_item)
        self.subtitle.dismissed.connect(self.core.clear_selection)
        self.quick_timer = QTimer(self)
        self.quick_timer.setSingleShot(True)
        self.quick_timer.setTimerType(Qt.PreciseTimer)
        self.quick_timer.timeout.connect(self.request_preview)
        self.subtitle.dismissed.connect(self.quick_timer.stop)
        self.subtitle.panel.asked.connect(self.ask)
        self.chats = {}
        self.chat_token = None
        self.document_revision = self.core.revision
        root = QVBoxLayout(self)
        top = QHBoxLayout()
        self.key = ApiKeyEdit()
        try:
            self.key.setText(core.load_deepseek_api_key())
        except ValueError as exc:
            self.key.setToolTip(f'启动时读取密钥失败：{exc}\n请输入 API Key；请求不会重新读取本地配置。')
        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.addItems(['deepseek-flash', 'deepseek-v4-pro'])
        self.submit_button = QPushButton('标注学习元素')
        self.demo_button = QPushButton('离线演示')
        self.subtitle_button = QPushButton('显示字幕悬浮窗')
        self.subtitle.visibility_changed.connect(
            lambda visible: self.subtitle_button.setText('关闭字幕悬浮窗' if visible else '显示字幕悬浮窗')
        )
        for widget in (
            QLabel('DeepSeek API Key'),
            self.key,
            QLabel('模型'),
            self.model,
            self.submit_button,
            self.demo_button,
            self.subtitle_button,
        ):
            top.addWidget(widget)
        root.addLayout(top)
        splitter = QSplitter()
        self.annotation_library = PromptEditor(prompt_path('annotation.txt'))
        self.prompt = self.annotation_library.editor
        self.prompt.setPlaceholderText('第一层：中文标注提示词')
        self.explanation_library = PromptEditor(prompt_path('explanation.txt'))
        self.explanation_prompt = self.explanation_library.editor
        self.detail_library = PromptEditor(prompt_path('detail.txt'))
        self.detail_prompt = self.detail_library.editor
        self.followup_library = PromptEditor(prompt_path('followup.txt'))
        self.followup_prompt = self.followup_library.editor
        self.libraries = (self.annotation_library, self.explanation_library, self.detail_library, self.followup_library)
        prompt_tabs = QTabWidget()
        for library, label in zip(self.libraries, ('标注', '速览', '详解', '追问')):
            prompt_tabs.addTab(library, label)
        requests = QTabWidget()
        self.annotation_preview = QPlainTextEdit()
        self.annotation_preview.setReadOnly(True)
        requests.addTab(self.annotation_preview, '第一层待发')
        explanation_page = QWidget()
        explanation_box = QVBoxLayout(explanation_page)
        explanation_box.addWidget(QLabel('选择条目预览速览或详解。追问含对话上下文，见发送快照。'))
        self.preview_item = QComboBox()
        self.preview_item.addItem('未选择标注', None)
        explanation_box.addWidget(self.preview_item)
        self.explanation_preview = QPlainTextEdit()
        self.explanation_preview.setReadOnly(True)
        self.detail_preview = QPlainTextEdit()
        self.detail_preview.setReadOnly(True)
        preview_tabs = QTabWidget()
        preview_tabs.addTab(self.explanation_preview, '速览')
        preview_tabs.addTab(self.detail_preview, '详解')
        explanation_box.addWidget(preview_tabs)
        requests.addTab(explanation_page, '解释待发')
        history_page = QWidget()
        history_box = QVBoxLayout(history_page)
        history_box.addWidget(QLabel('实际提交给请求线程的快照，不代表请求成功；缓存/离线演示不会新增。'))
        self.history_selector = QComboBox()
        history_box.addWidget(self.history_selector)
        self.history_view = QPlainTextEdit('尚未发送请求。')
        self.history_view.setReadOnly(True)
        history_box.addWidget(self.history_view)
        requests.addTab(history_page, '发送快照')
        prompt_tabs.addTab(requests, '完整 AI 请求')
        splitter.addWidget(prompt_tabs)
        panel = QWidget()
        side = QVBoxLayout(panel)
        side.addWidget(QLabel('英文原文'))
        self.english = QPlainTextEdit()
        self.english.setMaximumHeight(160)
        side.addWidget(self.english)
        filters = QHBoxLayout()
        self.filters = {}
        for category, (label, _, _) in CATEGORIES.items():
            check = QCheckBox(label)
            check.setChecked(True)
            check.toggled.connect(self.render)
            self.filters[category] = check
            filters.addWidget(check)
        side.addLayout(filters)
        side.addWidget(QLabel('返回文本显示于独立半透明字幕窗。拖动空白处移动；滚轮浏览长文本。'))
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(['层级', '子类', '标准形式'])
        self.tree.setColumnWidth(0, 140)
        self.tree.setColumnWidth(1, 180)
        self.tree.itemClicked.connect(lambda entry, _: self.highlight_item_json(entry.data(0, Qt.UserRole)))
        side.addWidget(self.tree)
        self.details = QLabel('单击标注速览，再点同一项或双击进入详解与追问。点击列表定位 JSON。')
        self.details.setWordWrap(True)
        self.details.setTextFormat(Qt.PlainText)
        side.addWidget(self.details)
        self.raw = QPlainTextEdit()
        self.raw.setPlaceholderText('粘贴或修改返回的 JSON，然后点击“应用 JSON / 重新渲染”。')
        side.addWidget(QLabel('返回 JSON（可编辑，按句分组、范围标签定位）'))
        self.apply_json_button = QPushButton('应用 JSON / 重新渲染')
        self.apply_json_button.clicked.connect(self.apply_json)
        side.addWidget(self.apply_json_button)
        side.addWidget(self.raw)
        self.error_tree = QTreeWidget()
        self.error_tree.setHeaderLabels(['提醒条目（点击定位）', '细节'])
        self.error_tree.setColumnWidth(0, 180)
        self.error_tree.setMaximumHeight(150)
        self.error_tree.hide()
        self.error_tree.itemClicked.connect(self.navigate_error)
        self.raw.textChanged.connect(self.clear_errors)
        side.addWidget(self.error_tree)
        splitter.addWidget(panel)
        splitter.setSizes([420, 700])
        root.addWidget(splitter)
        self.status = QLabel('先标注，点击后按需解释；同一文本内缓存解释。密钥不落盘。')
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        root.addWidget(self.status)
        self.submit_button.clicked.connect(self.submit)
        self.demo_button.clicked.connect(self.demo)
        self.subtitle_button.clicked.connect(self.toggle_subtitle)
        self.poll_timer = QTimer(self)
        self.poll_timer.timeout.connect(self.poll)
        self.poll_timer.start(80)
        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.setInterval(80)
        self.preview_timer.timeout.connect(self.refresh_request_previews)
        for editor in (self.prompt, self.explanation_prompt, self.detail_prompt, self.english):
            editor.textChanged.connect(lambda: self.preview_timer.start())
        self.model.currentTextChanged.connect(lambda *_: self.preview_timer.start())
        self.preview_item.currentIndexChanged.connect(lambda *_: self.refresh_request_previews())
        self.history_selector.currentIndexChanged.connect(self.show_history)
        self.refresh_request_previews()

    def refresh_request_previews(self):
        first = compose_annotation_payload(
            self.english.toPlainText(), self.prompt.toPlainText(), self.model.currentText()
        )
        self.annotation_preview.setPlainText('待发送预览（未通过输入校验时不会发送）。\n\n' + format_request(first))
        number = self.preview_item.currentData()
        item = self.items[number] if number is not None and number < len(self.items) else None
        second = compose_explanation_payload(
            self.source, item, self.explanation_prompt.toPlainText(), self.model.currentText()
        )
        note = (
            '仅预览；命中缓存或离线演示时不会发送。' if item else '未选标注，annotation 为占位 null；此状态不会发送。'
        )
        self.explanation_preview.setPlainText(note + '\n\n' + format_request(second))

        detail = compose_explanation_payload(
            self.source, item, self.detail_prompt.toPlainText(), self.model.currentText()
        )
        detail['max_tokens'] = core.DISCUSSION_MAX_TOKENS
        self.detail_preview.setPlainText(note + '\n\n' + format_request(detail))

    def record_request(self, layer, payload):
        snapshot = json.loads(json.dumps(payload, ensure_ascii=False))
        self.request_history.append({'layer': layer, 'payload': snapshot})
        self.history_selector.addItem(f"{len(self.request_history)} · {layer} · {time.strftime('%H:%M:%S')}")
        self.history_selector.setCurrentIndex(len(self.request_history) - 1)
        self.show_history(len(self.request_history) - 1)

    def show_history(self, index):
        if 0 <= index < len(self.request_history):
            record = self.request_history[index]
            self.history_view.setPlainText(record['layer'] + ' · 发送快照\n\n' + format_request(record['payload']))

    def toggle_subtitle(self):
        if self.subtitle.isVisible():
            self.subtitle.close()
        else:
            self.show_subtitle()

    def show_subtitle(self):
        self.subtitle.show()
        self.subtitle.raise_()
        self.subtitle.panel.keep_above()

    def render(self, *_):
        enabled = {key for key, check in self.filters.items() if check.isChecked()}
        previous = self.subtitle.current
        waiting = previous is not None and self.subtitle.items[previous].get('metadata_pending')
        self.subtitle.set_content(self.source, self.items, enabled)
        current = self.subtitle.current
        self.tree.clear()
        for number, item in enumerate(self.items):
            if item['category'] in enabled:
                entry = QTreeWidgetItem([CATEGORIES[item['category']][0], item['subtype'], item['unit']])
                entry.setData(0, Qt.UserRole, number)
                self.tree.addTopLevelItem(entry)
                if number == current:
                    self.tree.setCurrentItem(entry)
        if current is None:
            self.details.setText('单击标注速览，再点同一项或双击进入详解与追问。点击列表定位 JSON。')
        self.preview_item.blockSignals(True)
        self.preview_item.clear()
        self.preview_item.addItem('未选择标注', None)
        for number, item in enumerate(self.items):
            self.preview_item.addItem((item['subtype'] + ' · ' if item['subtype'] else '') + item['unit'], number)
        if current is not None:
            self.preview_item.setCurrentIndex(self.preview_item.findData(current))
        self.preview_item.blockSignals(False)
        self.refresh_request_previews()
        if waiting and current is not None and not self.items[current].get('metadata_pending'):
            if self.subtitle.waiting_detail:
                self.expand(current)
            else:
                self.request_preview()

    def display_explanation(self, number, text, reveal=True):
        if self.subtitle.current != number or self.subtitle.panel.isVisible():
            return
        if reveal and not self.subtitle.isVisible():
            self.show_subtitle()
        anchor = self.subtitle.anchor()
        if anchor is not None:
            self.subtitle.preview.present(self.items[number], text, anchor)
        item = self.items[number]
        quotes = ' / '.join(self.source[a:b] for a, b in item['ranges'])
        self.details.setText(
            f"{item['subtype'] + ' · ' if item['subtype'] else ''}{item['unit']}\n原文：{quotes}\n{text}"
        )

    def select_item(self, number, double=False):
        if not 0 <= number < len(self.items):
            return
        if self.subtitle.current == number:
            if self.subtitle.preview.isVisible():
                self.expand(number)
            return
        double = double or (self.subtitle.panel.isVisible() and self.subtitle.current is None)
        self.subtitle.dismiss()
        self.subtitle.current = number
        self.subtitle.last_key = core.annotation_key(self.items[number])
        self.subtitle.waiting_detail = double
        self.preview_item.setCurrentIndex(self.preview_item.findData(number))
        self.refresh_request_previews()
        for i in range(self.tree.topLevelItemCount()):
            entry = self.tree.topLevelItem(i)
            if entry.data(0, Qt.UserRole) == number:
                self.tree.setCurrentItem(entry)
                break
        if double and not self.items[number].get('metadata_pending'):
            self.expand(number)
            return
        if self.offline:
            self.display_explanation(number, DEMO_EXPLANATIONS[number])
            return
        # Show the card immediately but don't bill a separate preview for a double click.
        token = self.core.explanation_token(number, self.explanation_prompt.toPlainText(), self.model.currentText())
        if (
            self.items[number].get('metadata_pending')
            or not self.key.text().strip()
            or token in self.core.explanation_cache
        ):
            self.request_preview()
        else:
            self.display_explanation(number, '正在解释…')
            self.quick_timer.start(QApplication.doubleClickInterval())

    def request_preview(self):
        number = self.subtitle.current
        if number is None or self.subtitle.panel.isVisible():
            return
        try:
            result = self.core.explain(
                number, self.explanation_prompt.toPlainText(), self.model.currentText(), key=self.input_api_key()
            )
        except ValueError as exc:
            self.display_explanation(number, str(exc))
            return
        self.display_explanation(number, result['text'])
        if result['payload'] is not None:
            self.record_request('第二层 · 速览', result['payload'])

    def expand(self, number):
        item = self.items[number]
        anchor = self.subtitle.anchor()
        if item.get('metadata_pending'):
            self.subtitle.waiting_detail = True
            return
        if anchor is None:
            anchor = self.subtitle.frameGeometry()
        self.core.clear_selection()
        self.quick_timer.stop()
        origin = self.subtitle.preview.geometry() if self.subtitle.preview.isVisible() else anchor
        self.subtitle.preview.hide()
        self.details.setText(f"{item['unit']} · 详解与追问请查看浮动面板。")
        self.chat_token = self.core.explanation_token(
            number, self.detail_prompt.toPlainText(), self.model.currentText()
        )
        chat = self.chats.setdefault(self.chat_token, Conversation())
        panel = self.subtitle.panel
        self.subtitle.panel_button.setChecked(True)
        panel.present(item, anchor, origin, self.offline)
        if self.offline:
            chat.answer = f'**本句用法**\n\n{DEMO_EXPLANATIONS[number]}\n\n**例句**\n\n{DEMO_EXAMPLES[number]}'
        if chat.answer or chat.pending:
            panel.render(chat, self.offline)
        else:
            self.ask('')

    def ask(self, question):
        if self.offline or self.subtitle.panel.isHidden() or self.chat_token not in self.chats:
            return
        chat = self.chats[self.chat_token]
        if chat.pending or (chat.answer and not question):
            return
        number = self.subtitle.current
        if number is None:
            return
        detail_prompt, model = self.chat_token[-2:]
        if not chat.answer and detail_prompt != self.detail_prompt.toPlainText():
            self.expand(number)
            return
        prompt = self.followup_prompt.toPlainText() if question else detail_prompt
        chat.question = question
        chat.error = ''
        try:
            payload = self.core.discuss(
                number, prompt, model, chat.messages(), key=self.input_api_key(), detail_prompt=detail_prompt
            )
        except ValueError as exc:
            chat.finish(str(exc), False)
        else:
            chat.pending = True
            self.record_request('追问' if question else '语境详解', payload)
        self.subtitle.panel.render(chat)

    def demo(self):
        if self.busy:
            return
        self.english.setPlainText(SAMPLE)
        self.raw.setPlainText(json.dumps(DEMO, ensure_ascii=False, indent=2))
        result = self.core.apply_json(SAMPLE, self.raw.toPlainText())
        self.offline = True
        self.show_document(result)
        self.status.setText('离线演示 · 无 API 请求')

    def clear_errors(self):
        self.error_tree.clear()
        self.error_tree.hide()
        self.raw.setExtraSelections([])

    def navigate_error(self, entry, column=0):
        select_range(self.raw, *entry.data(0, Qt.UserRole))

    def show_json_error(self, error):
        self.clear_errors()
        content = self.raw.toPlainText()
        locations = self.rendered_locations if content == self.rendered_raw else core.decode_best_effort(content)[1]
        entries = core.warning_locations(content, locations, getattr(error, 'errors', [error]))
        for label, message, start, end in entries:
            entry = QTreeWidgetItem([label, message])
            entry.setToolTip(1, message)
            entry.setData(0, Qt.UserRole, (start, end))
            self.error_tree.addTopLevelItem(entry)
        self.error_tree.setVisible(bool(entries))
        if entries:
            self.error_tree.setCurrentItem(self.error_tree.topLevelItem(0))
            self.navigate_error(self.error_tree.topLevelItem(0))

    def apply_json(self):
        if self.busy:
            return
        self.apply_result(self.raw.toPlainText(), self.english.toPlainText(), '本地重新渲染 · 无 API 请求')

    def apply_result(self, raw, source, label):
        result = self.core.apply_json(source, raw)
        self.offline = self.offline and source == SAMPLE and result['items'] == self.items
        self.show_document(result, label)

    def show_document(self, result, label='解析完成'):
        new_document = self.document_revision != self.core.revision
        if new_document:
            self.document_revision = self.core.revision
            self.chats.clear()
            self.chat_token = None
            self.subtitle.dismiss()
            self.subtitle.last_key = None
        changed = self.source != result['source'] or self.items != result['items']
        self.source, self.items = result['source'], result['items']
        self.rendered_raw, self.rendered_locations = result['raw'], result['locations']
        if changed:
            self.render()
        if new_document and not self.subtitle.isVisible():
            self.show_subtitle()
        self.clear_errors()
        issues = result['warnings']
        if issues:
            notice = AnnotationError('解析提醒')
            notice.errors = issues
            self.show_json_error(notice)
        self.status.setToolTip('\n'.join(str(i) for i in issues))
        self.status.setText(
            f'{label} · {len(self.items)} 个可用标注 · {len(issues)} 条提醒'
            + ('；已显示本次原文。' if not self.items else '')
        )

    def highlight_item_json(self, number):
        if not isinstance(number, int) or not 0 <= number < len(self.items):
            return
        raw = self.raw.toPlainText()
        if raw != self.rendered_raw:
            self.status.setText('提醒：返回 JSON 已编辑，请先应用后再定位元素。')
            return
        item = self.items[number]
        annotation = item['annotation']
        ranges = core.item_json_ranges(item, raw, self.rendered_locations)
        selections = []
        offsets = utf16_offsets(raw)
        for start, end in ranges:
            selection = QTextEdit.ExtraSelection()
            selection.cursor = range_cursor(self.raw, offsets, start, end)
            selection.format.setBackground(QColor('#665128'))
            selection.format.setForeground(QColor('#fff1bc'))
            selections.append(selection)
        self.raw.setExtraSelections(selections)
        if selections:
            self.raw.setTextCursor(selections[0].cursor)
            self.raw.setFocus()
            self.raw.ensureCursorVisible()
        self.details.setText(
            f"JSON 定位 · 第 {annotation['sentence_index']} 句 · {annotation['id']} · {item['unit']}\n已标出属性记录与 {len(ranges) - 1} 个范围片段；点击字幕标注可查看解释。"
        )

    def set_busy(self, busy):
        self.busy = busy
        for widget in (
            self.submit_button,
            self.demo_button,
            self.prompt,
            self.english,
            self.raw,
            self.apply_json_button,
        ):
            widget.setEnabled(not busy)

    def submit(self):
        if self.busy:
            return
        try:
            result = self.core.annotate(
                self.english.toPlainText(),
                self.prompt.toPlainText(),
                self.model.currentText(),
                key=self.input_api_key(),
            )
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.offline = False
        self.raw.clear()
        self.show_document(self.core.document)
        self.set_busy(True)
        self.status.setText('正在标注…')
        if result['payload'] is not None:
            self.record_request('第一层 · 标注', result['payload'])

    def input_api_key(self):
        key = self.key.text().strip()
        if not key:
            raise ValueError('请输入 API Key；请求仅使用输入框中的密钥。')
        return key

    def poll(self):
        for event in self.core.poll():
            if event['kind'] == 'discussion':
                token = event['token']
                chat = self.chats.get(token)
                if chat is not None:
                    chat.finish(event['data'], event['success'])
                    if (
                        token == self.chat_token
                        and self.subtitle.current is not None
                        and self.subtitle.panel.isVisible()
                    ):
                        self.subtitle.panel.render(chat)
                continue
            if event['kind'] == 'explanation':
                number = self.subtitle.current
                if (
                    event['selected']
                    and number is not None
                    and event['token'] == self.core.selected_explanation
                    and event['token'][1] == core.annotation_key(self.items[number])
                ):
                    self.display_explanation(number, event['data'], reveal=False)
                continue
            partial = event.get('partial', False)
            self.set_busy(partial)
            if event.get('document') is not None:
                result = event['document']
                self.raw.setPlainText(result['raw'])
                phase = '流式标注中' if partial else '返回解析'
                self.show_document(result, f"{phase} · {event['elapsed']:.1f} 秒")
                reason = event.get('finish_reason')
                if reason == 'length':
                    self.status.setText(
                        self.status.text() + ' · 提醒：输出达到 token 上限，后面的句子可能缺少标注；请缩短原文后重试。'
                    )
                elif reason not in (None, 'stop'):
                    self.status.setText(self.status.text() + f' · 提醒：响应未正常结束（{reason}），请检查完整性。')
            if not event['success']:
                self.status.setText('请求提醒：' + event['data'] + '；已保留本次原文及已接收标注，结果可能不完整。')

    def closeEvent(self, event):
        unsaved = any(library.has_unsaved() for library in self.libraries)
        if unsaved and not confirm_discard(self, '有未保存的提示词草稿。是否放弃草稿并关闭？'):
            event.ignore()
            return
        self.core.close()
        self.preview_timer.stop()
        self.poll_timer.stop()
        self.subtitle.close()
        super().closeEvent(event)


if __name__ == '__main__':
    app = QApplication(sys.argv)
    window = AnnotationWindow()
    window.show()
    sys.exit(app.exec())
