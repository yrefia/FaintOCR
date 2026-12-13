"""Qt owner of a single learning document, its selection and ongoing discussions."""

from collections import OrderedDict

from PySide6.QtCore import QObject, QTimer, Signal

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
        self._active = None
        self.local_answer = None
        self.layers = None
        self.document_revision = self.core.revision
        self.cache_size = cache_size
        self._annotations = OrderedDict()
        self._cache_key = None
        self._waiting_ai = False

        subtitle.preview_requested.connect(self.hover_item)
        subtitle.selected.connect(self.select_item)
        subtitle.chat_requested.connect(self.open_chat)
        subtitle.dismissed.connect(self.leave_item)
        subtitle.preview.clicked.connect(self.expand_preview)
        subtitle.detail.retried.connect(lambda: self.ask(''))
        subtitle.panel.asked.connect(self.ask)
        subtitle.panel.suggested.connect(lambda text: self.ask(text, shortcut=True))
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
            self.request_sent.emit('标注与速览', result['payload'])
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
        previous = self.subtitle.current
        waiting = previous is not None and self.subtitle.items[previous].get('metadata_pending')
        self.subtitle.set_content(self.source, self.items, self.layers)
        current = self.subtitle.current
        if waiting and current is not None:
            if self.items[current].get('metadata_pending') and self.core.annotation_pending:
                return
            if self.subtitle.waiting_detail and not self.items[current].get('metadata_pending'):
                self.expand(current)
            else:
                self.show_preview(current)

    def leave_item(self):
        chat = self.chats.get(self.chat_token)
        if self._active is self.subtitle.panel and chat is not None and not (chat.pending and chat.question):
            chat.draft = self.subtitle.panel.input.text()
        self._active = None
        self.chat_token = None
        self._waiting_ai = False

    def show_preview(self, number, error=''):
        """The preview travels with the annotation, even for cached and offline documents."""
        item = self.items[number]
        if item.get('metadata_pending'):
            error = '正在接收标注…' if self.core.annotation_pending else '标注不完整，请重试。'
        text = core.preview_text(item)
        if not text and not error:
            error = '此标注未附速览，点击查看详解。'
        anchor = self.subtitle.anchor()
        if anchor is not None:
            self.subtitle.preview.present(item, error, anchor)
        quotes = ' / '.join(self.source[a:b] for a, b in item['ranges'])
        self.description_changed.emit(
            f"{item['subtype'] + ' · ' if item['subtype'] else ''}{item['unit']}\n原文：{quotes}\n{error or text}"
        )

    def expand_preview(self):
        if self.subtitle.current is not None:
            self.select_item(self.subtitle.current)

    def _choose(self, number):
        self.subtitle.dismiss()
        self.subtitle.current = number
        self.item_selected.emit(number)

    def open_chat(self):
        """Open a conversation about the current text without selecting an arbitrary item."""
        self.subtitle.dismiss()
        self.chat_token = self.core.explanation_token(None, '', self.settings.model())
        chat = self.chats.setdefault(self.chat_token, Conversation())
        self._active = self.subtitle.panel
        self._active.present(None, self.subtitle.window().frameGeometry(), None, self.offline, chat.draft)
        self._active.render(chat)
        self.subtitle.panel_button.setChecked(True)

    def hover_item(self, number):
        if not 0 <= number < len(self.items) or self._active is not None or self.subtitle.waiting_detail:
            return
        if self.subtitle.current != number:
            self._choose(number)
        self.show_preview(number)

    def select_item(self, number, double=False):
        """A click always requests detail. A repeated click just opens the AI pane."""
        if not 0 <= number < len(self.items):
            return
        if self.subtitle.current != number:
            self._choose(number)
        elif self._active is self.subtitle.panel:
            self.subtitle.panel.input.setFocus()
            return
        self._waiting_ai = double or self.subtitle.waiting_detail or self._active is self.subtitle.detail
        self.expand(number)

    def expand(self, number):
        item = self.items[number]
        anchor = self.subtitle.anchor()
        if item.get('metadata_pending'):
            self.subtitle.waiting_detail = True
            self.show_preview(number)
            return
        self.subtitle.waiting_detail = False
        if anchor is None:
            anchor = self.subtitle.window().frameGeometry()
        try:
            detail = self.settings.prompt('detail.txt')
        except ValueError as exc:
            self.subtitle.detail.hide()
            self._active = None
            self.subtitle.panel_button.setChecked(False)
            self.show_preview(number, str(exc))
            return
        preview_rect = self.subtitle.preview.geometry() if self.subtitle.preview.isVisible() else None
        self.subtitle.preview.hide()
        self.description_changed.emit(f"{item['unit']} · 详解与追问请查看浮动面板。")
        self.chat_token = self.core.explanation_token(number, detail, self.settings.model())
        chat = self.chats.setdefault(self.chat_token, Conversation())
        self.subtitle.panel_button.setChecked(self._waiting_ai)
        if self._waiting_ai:
            origin = self.subtitle.detail.geometry() if self.subtitle.detail.isVisible() else anchor
            self.subtitle.detail.hide()
            self._active = self.subtitle.panel
            self._active.present(item, anchor, origin, self.offline, chat.draft)
        else:
            self._active = self.subtitle.detail
            self._active.present(item, anchor, preview_rect)
        self._waiting_ai = False
        if self.offline:
            chat.answer = self.local_answer(number)
        if chat.answer or chat.pending or chat.error:
            self._active.render(chat)
        else:
            self.ask('')

    def ask(self, question, *, shortcut=False):
        if self.offline or self._active is None or self._active.isHidden() or self.chat_token not in self.chats:
            return
        if question and self._active is not self.subtitle.panel:
            return
        chat = self.chats[self.chat_token]
        number = self.subtitle.current
        ready_for_question = number is None or bool(chat.answer)
        if chat.pending or ready_for_question != bool(question):
            return
        detail_prompt, model = self.chat_token[-2:]
        chat.question = question
        chat.shortcut = shortcut
        chat.error = ''
        chat.partial = ''
        if question:
            chat.draft = self.subtitle.panel.input.text() if shortcut else ''
        try:
            if not question and detail_prompt != self.settings.prompt('detail.txt'):
                self._waiting_ai = self._active is self.subtitle.panel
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
            self.request_sent.emit('追问' if question else '详解', payload)
        self._active.render(chat)

    def poll(self):
        for event in self.core.poll():
            if event['kind'] == 'discussion':
                token = event['token']
                chat = self.chats.get(token)
                if chat is not None:
                    if event.get('partial'):
                        chat.partial = event['data']
                    else:
                        chat.finish(event['data'], event['success'])
                    if token == self.chat_token and self._active is not None and self._active.isVisible():
                        self._active.render(chat)
                continue
            if event['kind'] != 'annotation':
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
        self.poll_timer.stop()
        self.subtitle.dismiss()
        self.core.close()
        self.chats.clear()
        self._annotations.clear()
