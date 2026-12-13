"""Learning annotation application entry point."""

from pathlib import Path
import importlib.util
import sys
import json
import time

# 已安装（含 pip install -e .）时直接使用安装的包；未安装时才回退到仓库内 packages/。
if importlib.util.find_spec('ia_learning_core') is None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'packages'))
from ia_learning_core import application_version, core, prompt_path
from ia_learning_core.view import rgba
from ia_learning_core.controller import LearningController
from ia_learning_core.settings import LearningSettings, MODELS
from ia_learning_core.subtitle import LearningWidget
from ia_learning_core.core import (
    CATEGORIES,
    AnnotationError,
    compose_annotation_payload,
    compose_explanation_payload,
    format_request,
)

# runpy 与测试不会把入口所在目录加入 sys.path，显式加入 Demo 模块目录。
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_data import SAMPLE, DEMO, DEMO_EXPLANATIONS, DEMO_EXAMPLES
from ia_learning_core.explanations import SHELL
from prompt_editor import PromptEditor, confirm_discard
from diagnostics import highlight_ranges, select_range
from PySide6.QtCore import Qt, QRectF, QTimer
from PySide6.QtGui import QPainter, QPen, QLinearGradient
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
    QTabWidget,
    QCheckBox,
    QComboBox,
    QToolButton,
)

DEMO_TITLE = f'FaintOCR Demo {application_version()}'.strip()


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


class SubtitleWindow(LearningWidget):
    """Floating shell around the same widget embedded in FaintOCR."""

    def __init__(self):
        super().__init__(flags=Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setWindowTitle(f'{DEMO_TITLE} · 字幕')
        self.resize(980, 180)
        self.position_children()

    def fit_content(self):
        screen = self.screen().availableGeometry()
        self.resize(
            self.width(),
            max(self.height(), min(max(180, int(self.view.content_height + 66)), int(screen.height() * 0.6))),
        )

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


class AnnotationWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f'{DEMO_TITLE} · 学习元素标注')
        self.resize(1120, 760)
        self.source, self.items = '', []
        # 最近一次渲染所用的返回 JSON 及其位置索引，用于判断编辑区是否已改动。
        self.rendered_raw, self.rendered_locations = None, {}
        self.busy = False
        self.request_history = []
        self.subtitle = SubtitleWindow()
        root = QVBoxLayout(self)
        top = QHBoxLayout()
        self.key = ApiKeyEdit()
        try:
            self.key.setText(core.load_deepseek_api_key())
        except ValueError as exc:
            self.key.setToolTip(f'启动时读取密钥失败：{exc}\n请输入 API Key；请求不会重新读取本地配置。')
        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.addItems(MODELS)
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
        editors = {library.file.path.name: library.editor for library in self.libraries}
        self.learning = LearningController(
            self.subtitle,
            LearningSettings(self.model.currentText, self.input_api_key, lambda name: editors[name].toPlainText()),
        )
        self.learning.request_sent.connect(self.record_request)
        self.learning.annotation_received.connect(self.annotation_received)
        self.learning.item_selected.connect(self.highlight_selection)
        self.learning.description_changed.connect(self.details.setText)
        self.core = self.learning.core
        self.document_revision = self.core.revision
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
        if self.learning.layers != enabled:
            self.learning.layers = enabled
            self.learning.render()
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

    def highlight_selection(self, number):
        self.preview_item.setCurrentIndex(self.preview_item.findData(number))
        self.refresh_request_previews()
        for i in range(self.tree.topLevelItemCount()):
            entry = self.tree.topLevelItem(i)
            if entry.data(0, Qt.UserRole) == number:
                self.tree.setCurrentItem(entry)
                break

    def select_item(self, number, double=False):
        if not self.subtitle.isVisible():
            self.show_subtitle()
        self.learning.select_item(number, double)

    @property
    def offline(self):
        return self.learning.offline

    @property
    def quick_timer(self):
        return self.learning.quick_timer

    @property
    def chats(self):
        return self.learning.chats

    def request_preview(self):
        self.learning.request_preview()

    def ask(self, question):
        self.learning.ask(question)

    @staticmethod
    def local_answer(number, detail):
        if detail:
            return f'**本句用法**\n\n{DEMO_EXPLANATIONS[number]}\n\n**例句**\n\n{DEMO_EXAMPLES[number]}'
        return DEMO_EXPLANATIONS[number]

    def demo(self):
        if self.busy:
            return
        self.english.setPlainText(SAMPLE)
        self.raw.setPlainText(json.dumps(DEMO, ensure_ascii=False, indent=2))
        result = self.learning.apply_json(SAMPLE, self.raw.toPlainText(), local_answer=self.local_answer)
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
        offline = self.offline
        result = self.learning.apply_json(source, raw)
        if offline and source == SAMPLE and result['items'] == self.items:
            self.learning.local_answer = self.local_answer
        self.show_document(result, label)

    def show_document(self, result, label='解析完成'):
        new_document = self.document_revision != self.core.revision
        if new_document:
            self.document_revision = self.core.revision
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
        highlight_ranges(self.raw, raw, ranges)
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
            self.learning.annotate(self.english.toPlainText())
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.raw.clear()
        self.show_document(self.core.document)
        self.set_busy(True)
        self.status.setText('正在标注…')

    def input_api_key(self):
        key = self.key.text().strip()
        if not key:
            raise ValueError('请输入 API Key；请求仅使用输入框中的密钥。')
        return key

    def poll(self):
        self.learning.poll()

    def annotation_received(self, event):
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
        self.learning.close()
        self.preview_timer.stop()
        self.subtitle.close()
        super().closeEvent(event)


if __name__ == '__main__':
    app = QApplication(sys.argv)
    window = AnnotationWindow()
    window.show()
    sys.exit(app.exec())
