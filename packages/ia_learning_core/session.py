"""Conversation history for one document, item, model and detail prompt."""

from dataclasses import dataclass, field
import json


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
