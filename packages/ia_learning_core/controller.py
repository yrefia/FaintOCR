"""Qt owner of a single learning document, its selection and ongoing discussions."""

from collections import OrderedDict

from PySide6.QtCore import QObject, QTimer, Signal, Qt
from PySide6.QtWidgets import QApplication

from . import core
from .session import Conversation
from .settings import LearningSettings
from .subtitle import LearningWidget


class LearningController(QObject):
    request_sent = Signal(str, object)
    annotation_received = Signal(object)
    item_selected = Signal(int)
    description_changed = Signal(str)

    def __init__(self, subtitle: LearningWidget, settings: LearningSettings, *, cache_size=0):
        super().__init__(subtitle)
        self.subtitle = subtitle
        self.settings = settings
        self.core = core.LearningCore()
        self.chats = {}
        self.chat_token = None
        self.local_answer = None
        self.layers = None
        self.document_revision = self.core.revision
        self.cache_size = cache_size
        self._annotations = OrderedDict()
        self._cache_key = None

        self.quick_timer = QTimer(self)
        self.quick_timer.setSingleShot(True)
        self.quick_timer.setTimerType(Qt.PreciseTimer)
        self.quick_timer.timeout.connect(self.request_preview)
        subtitle.selected.connect(self.select_item)
        subtitle.dismissed.connect(self.core.clear_selection)
        subtitle.dismissed.connect(self.quick_timer.stop)
        subtitle.panel.asked.connect(self.ask)
        self.poll_timer = QTimer(self)
        self.poll_timer.timeout.connect(self.poll)
        self.poll_timer.start(80)

    @property
    def offline(self):
        return self.local_answer is not None

    @property
    def source(self):
        return self.core.document['source']

    @property
    def items(self):
        return self.core.document['items']

    def set_text(self, text):
        """Invalidate prior replies without billing a request."""
        self._cache_key = None
        self.local_answer = None
        self.core.set_text(text)
        self.render()

    def annotate(self, source):
        prompt = self.settings.prompt('annotation.txt')
        model = self.settings.model().strip()
        key = (source, prompt, model)
        if key in self._annotations:
            self._annotations.move_to_end(key)
            self.apply_json(source, self._annotations[key])
            return 'cached'
        result = self.core.annotate(source, prompt, model, key=self.settings.key())
        if result['state'] == 'started':
            self.local_answer = None
            self._cache_key = key
            self.render()
            self.request_sent.emit('第一层 · 标注', result['payload'])
        return result['state']

    def apply_json(self, source, raw, *, local_answer=None):
        self._cache_key = None
        document = self.core.apply_json(source, raw)
        self.local_answer = local_answer
        self.render()
        return document

    def render(self):
        if self.document_revision != self.core.revision:
            self.document_revision = self.core.revision
            self.chats.clear()
            self.chat_token = None
            self.subtitle.dismiss()
            self.subtitle.last_key = None
        previous = self.subtitle.current
        waiting = previous is not None and self.subtitle.items[previous].get('metadata_pending')
        self.subtitle.set_content(self.source, self.items, self.layers)
        current = self.subtitle.current
        if waiting and current is not None and not self.items[current].get('metadata_pending'):
            if self.subtitle.waiting_detail:
                self.expand(current)
            else:
                self.request_preview()

    def display_explanation(self, number, text):
        if self.subtitle.current != number or self.subtitle.panel.isVisible():
            return
        anchor = self.subtitle.anchor()
        if anchor is not None:
            self.subtitle.preview.present(self.items[number], text, anchor)
        item = self.items[number]
        quotes = ' / '.join(self.source[a:b] for a, b in item['ranges'])
        self.description_changed.emit(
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
        self.item_selected.emit(number)
        if double and not self.items[number].get('metadata_pending'):
            self.expand(number)
            return
        if self.offline:
            self.display_explanation(number, self.local_answer(number, False))
            return
        # Show the card immediately but don't bill a separate preview for a double click.
        try:
            self.settings.key()
            token = self.core.explanation_token(number, self.settings.prompt('explanation.txt'), self.settings.model())
        except ValueError as exc:
            self.display_explanation(number, str(exc))
            return
        if self.items[number].get('metadata_pending') or token in self.core.explanation_cache:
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
                number, self.settings.prompt('explanation.txt'), self.settings.model(), key=self.settings.key()
            )
        except ValueError as exc:
            self.display_explanation(number, str(exc))
            return
        self.display_explanation(number, result['text'])
        if result['payload'] is not None:
            self.request_sent.emit('第二层 · 速览', result['payload'])

    def expand(self, number):
        item = self.items[number]
        anchor = self.subtitle.anchor()
        if item.get('metadata_pending'):
            self.subtitle.waiting_detail = True
            return
        if anchor is None:
            anchor = self.subtitle.window().frameGeometry()
        self.core.clear_selection()
        self.quick_timer.stop()
        origin = self.subtitle.preview.geometry() if self.subtitle.preview.isVisible() else anchor
        self.subtitle.preview.hide()
        self.description_changed.emit(f"{item['unit']} · 详解与追问请查看浮动面板。")
        try:
            detail = self.settings.prompt('detail.txt')
        except ValueError as exc:
            self.display_explanation(number, str(exc))
            return
        self.chat_token = self.core.explanation_token(number, detail, self.settings.model())
        chat = self.chats.setdefault(self.chat_token, Conversation())
        panel = self.subtitle.panel
        self.subtitle.panel_button.setChecked(True)
        panel.present(item, anchor, origin, self.offline)
        if self.offline:
            chat.answer = self.local_answer(number, True)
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
        chat.question = question
        chat.error = ''
        try:
            if not chat.answer and detail_prompt != self.settings.prompt('detail.txt'):
                self.expand(number)
                return
            prompt = self.settings.prompt('followup.txt') if question else detail_prompt
            payload = self.core.discuss(
                number, prompt, model, chat.messages(), key=self.settings.key(), detail_prompt=detail_prompt
            )
        except ValueError as exc:
            chat.finish(str(exc), False)
        else:
            chat.pending = True
            self.request_sent.emit('追问' if question else '语境详解', payload)
        self.subtitle.panel.render(chat)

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
                    self.display_explanation(number, event['data'])
                continue
            document = event.get('document')
            if document is not None:
                if (
                    self.cache_size
                    and self._cache_key
                    and event['success']
                    and not event.get('partial')
                    and event.get('finish_reason') == 'stop'
                    and not document['warnings']
                ):
                    self._annotations[self._cache_key] = document['raw']
                    if len(self._annotations) > self.cache_size:
                        self._annotations.popitem(last=False)
                self.render()
            self.annotation_received.emit(event)

    def close(self):
        self.quick_timer.stop()
        self.poll_timer.stop()
        self.subtitle.dismiss()
        self.core.close()
        self.chats.clear()
        self._annotations.clear()
