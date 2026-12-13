"""Conversation history for one document, item, model and detail prompt."""

from dataclasses import dataclass, field
import json


@dataclass
class Conversation:
    answer: dict | str = ''
    exchanges: list[tuple[str, str]] = field(default_factory=list)
    pending: bool = False
    question: str = ''
    error: str = ''
    partial: dict | str = ''
    draft: str = ''
    shortcut: bool = False

    def messages(self):
        if not self.question:
            return []
        messages = []
        if self.answer:
            content = json.dumps(self.answer, ensure_ascii=False) if isinstance(self.answer, dict) else self.answer
            messages.append({'role': 'assistant', 'content': content})
        for question, answer in self.exchanges[-5:]:
            messages.extend([{'role': 'user', 'content': question}, {'role': 'assistant', 'content': answer}])
        messages.append({'role': 'user', 'content': self.question})
        return messages

    def finish(self, text, success=True):
        self.pending = False
        self.error = '' if success else text
        if self.question and not self.shortcut:
            self.draft = '' if success else self.question
        if success:
            self.partial = ''
            if self.question:
                self.exchanges.append((self.question, text))
            else:
                self.answer = text
            self.question = ''
