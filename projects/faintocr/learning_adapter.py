"""Route stable English subtitles to the shared learning UI on the Qt thread."""

from dataclasses import dataclass, replace
import re

from PySide6.QtCore import QObject, QTimer, Qt
from PySide6.QtWidgets import QToolButton

from ia_learning_core import core
from ia_learning_core.controller import LearningController
from ia_learning_core.settings import LearningSettings
from ia_learning_core.subtitle import LearningWidget


@dataclass(frozen=True)
class SubtitleResult:
    game: str
    source_lang: str
    target_lang: str
    generation: int = 0
    raw_text: str = ''
    original: str = ''
    translated: str = ''
    similarity: float = 0

    def with_text(self, raw, original, translated, score):
        return replace(self, raw_text=raw, original=original, translated=translated or '', similarity=float(score or 0))

    @property
    def matched(self):
        return bool(self.translated)

    @property
    def display_text(self):
        return self.original + ('\n' + self.translated if self.matched else '')

    @property
    def english(self):
        if self.source_lang == 'EN':
            text = self.original
        elif self.target_lang == 'EN':
            text = self.translated
        else:
            return ''
        return text if re.search('[a-zA-Z]', text) else ''

    @property
    def surrounding_text(self):
        if not self.matched:
            return '', ''
        if self.source_lang == 'EN':
            return '', '\n' + self.translated
        return self.original + '\n', ''


class SubtitleBody(LearningWidget):
    """Leave the shell's resize edges, status row and existing buttons accessible."""

    def position_children(self):
        self.view.MARGIN_X, self.view.MARGIN_TOP, self.view.MARGIN_BOTTOM = 13, 5, 5
        self.view.setGeometry(self.rect())
        self.reposition()


class LearningAdapter(QObject):
    OFF, MANUAL, AUTO = range(3)
    STABLE_MS = 800

    def __init__(self, host, settings, translate, exclude):
        super().__init__(host)
        self.host = host
        self.settings = settings
        self.translate = translate
        self.exclude = exclude
        self.mode = self.OFF
        self.controller = None
        self.widget = None
        self.latest = self.current = None
        self.state = 'waiting'
        self.error = ''
        self.closed = False
        self.manual_hold = False
        self.delay = QTimer(self)
        self.delay.setSingleShot(True)
        self.delay.setTimerType(Qt.PreciseTimer)
        self.delay.setInterval(self.STABLE_MS)
        self.delay.timeout.connect(self.auto_study)

    def _create_ui(self):
        # No key lookup, prompt I/O, poll loop or extra floating windows in default mode.
        self.widget = SubtitleBody(self.host)
        self.widget.hide()
        self.widget.view.set_font_size(self.host.subtitle_font_size)
        self.widget.panel_button.setParent(self.host)
        self.study_button = QToolButton(self.host)
        self.study_button.setCursor(Qt.PointingHandCursor)
        self.study_button.setStyleSheet(
            self.widget.panel_button.styleSheet()
            + """
            QToolButton:enabled {background:#534680; color:#f4f1ff; border-color:#9384c9;}
            QToolButton:hover:enabled {background:#69599c;}
        """
        )
        self.study_button.clicked.connect(self.study)
        self.controller = LearningController(
            self.widget, LearningSettings(self.settings.learning_model.currentText, self.api_key), cache_size=64
        )
        self.controller.annotation_received.connect(self.on_annotation)
        # Switching to another item also dismisses the old one. Resume only
        # after the selection handler has completed and no card is active.
        self.widget.dismissed.connect(self.release_hold)
        self.widget.dismissed.connect(self.resume, Qt.QueuedConnection)
        self.layout()
        self.exclude(self.widget.preview, 'LearningPreview')
        self.exclude(self.widget.panel, 'LearningDetail')

    def api_key(self):
        key = self.settings.learning_key.text().strip()
        if key:
            return key
        try:
            return core.load_deepseek_api_key()
        except ValueError as exc:
            raise ValueError(self.translate('learn_missing_key')) from exc

    def layout(self):
        if self.widget is None:
            return
        h = self.host._subtitle_height
        self.widget.setGeometry(18, 18, self.host.width() - 36, h - 64)
        self.study_button.setGeometry(31, h - 47, 65, 24)
        self.widget.panel_button.setGeometry(103, h - 47, 65, 24)

    def set_mode(self, mode):
        if self.closed or self.mode == mode:
            return
        self.mode = mode
        if mode != self.OFF and self.controller is None:
            self._create_ui()
        self.reset()

    def reset(self):
        self.delay.stop()
        if self.controller is None:
            return
        self.current = None
        self.manual_hold = False
        self.widget.hide()
        self.controller.set_text('')
        if self.mode == self.OFF:
            self.controller.poll_timer.stop()
            self.study_button.hide()
            self.widget.panel_button.hide()
            if self.latest is not None:
                self.host.update_text(self.latest.display_text)
            self.host.update()
            return
        self.controller.poll_timer.start()
        self.study_button.show()
        self.widget.panel_button.show()
        self.set_layers()
        self._display(self.latest)

    def invalidate(self):
        """Discard candidates captured before a region/language/matcher change."""
        self.latest = None
        self.reset()

    def set_layers(self):
        if self.controller is not None:
            self.controller.layers = {k for k, check in self.settings.learning_layers.items() if check.isChecked()}
            self.controller.render()
            self.refresh()

    def release_hold(self):
        self.manual_hold = False

    @property
    def reading(self):
        return self.manual_hold or (
            self.widget is not None and (self.widget.current is not None or self.widget.panel.isVisible())
        )

    def accept(self, result):
        if self.closed:
            return
        self.latest = result
        if self.mode == self.OFF:
            self.host.update_text(result.display_text)
            return
        if self.current and self.current.display_text == result.display_text and self.current.english == result.english:
            # Still receiving the same subtitle. Do not reset timers or redraw text.
            self.current = result
            self.refresh()
            return
        if self.mode == self.MANUAL and self.state == 'pending':
            # A manual click targets a specific sentence. Keep its response
            # readable if a new line arrives before the model finishes.
            self.manual_hold = True
        if self.reading:
            self.refresh()
        else:
            self._display(result)

    def resume(self):
        if not self.closed and self.mode and not self.reading and self.latest is not self.current:
            self._display(self.latest)

    def _display(self, result):
        old = self.current
        self.current = result
        if result is not None:
            self.host.update_text(result.display_text)
        text = result.english if result else ''
        if old is not None and result is not None and old.english == text:
            # OCR noise that maps to the same English sentence must not
            # restart the stability timer, discard a conversation or rebill.
            if text and old.display_text != result.display_text:
                self.widget.prefix, self.widget.suffix = result.surrounding_text
                self.controller.render()
            self.refresh()
            return
        self.delay.stop()
        self.error = ''
        self.state = 'waiting'
        self.widget.prefix, self.widget.suffix = result.surrounding_text if text else ('', '')
        self.controller.set_text(text)
        self.widget.setVisible(bool(text))
        if text:
            self.state = 'manual' if self.mode == self.MANUAL else 'stable'
            if self.mode == self.AUTO and self.host.isVisible():
                self.delay.start()
        self.refresh()

    def visibility_changed(self, visible):
        if self.closed or not self.mode:
            return
        if visible:
            if self.state == 'stable' and self.mode == self.AUTO:
                self.delay.start()
        else:
            self.delay.stop()
            self.widget.dismiss()

    def auto_study(self):
        if self.mode == self.AUTO and self.state == 'stable' and self.host.isVisible():
            self.study()

    def study(self):
        if self.closed or not self.mode or self.current is None or not self.current.english:
            return
        if self.has_new_subtitle():
            self.widget.dismiss()
            self.resume()
            return
        if self.controller.core.annotation_pending or self.state == 'ready':
            return
        self.delay.stop()
        self.error = ''
        try:
            result = self.controller.annotate(self.current.english)
        except ValueError as exc:
            self.error = str(exc)
            self.state = 'error'
        else:
            self.state = 'ready' if result == 'cached' else 'pending'
        self.refresh()

    def on_annotation(self, event):
        if self.closed or not self.mode:
            return
        if not event['success']:
            self.state = 'error'
            self.error = event['data']
        elif event.get('partial'):
            self.state = 'pending'
        elif event.get('finish_reason') not in (None, 'stop') or self.controller.core.document['warnings']:
            self.state = 'partial'
        else:
            self.state = 'ready'
        self.refresh()

    def has_new_subtitle(self):
        return (
            self.reading
            and self.latest is not None
            and self.current is not None
            and self.latest.display_text != self.current.display_text
        )

    def status(self):
        if self.has_new_subtitle():
            return self.translate('learn_paused')
        if self.error:
            return self.error
        return self.translate('learn_' + self.state, len(self.controller.items))

    def refresh(self):
        if not self.mode or self.closed:
            return
        waiting = self.has_new_subtitle()
        retry = self.state in ('error', 'partial')
        self.study_button.setText(
            self.translate('learn_follow' if waiting else 'learn_retry' if retry else 'learn_start')
        )
        self.study_button.setEnabled(waiting or retry or self.state == 'manual')
        self.widget.panel_button.setText(self.translate('learn_detail'))
        self.widget.panel_button.setToolTip(self.translate('learn_detail_hint'))
        self.widget.panel_button.setEnabled(any(self.widget.view.rects))
        self.host.update()

    def close(self):
        self.closed = True
        self.delay.stop()
        if self.controller is not None:
            self.controller.close()
            self.widget.hide()
