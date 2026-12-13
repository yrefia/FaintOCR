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

    def messages(self):
        if not self.answer:
            return []

        def assistant(reply):
            payload = reply if isinstance(reply, dict) else {'explanation': reply}
            return {'role': 'assistant', 'content': json.dumps(payload, ensure_ascii=False)}

        messages = [assistant(self.answer)]
        for question, answer in self.exchanges[-5:]:
            messages.extend([{'role': 'user', 'content': question}, assistant(answer)])
        messages.append({'role': 'user', 'content': self.question})
        return messages

    def finish(self, text, success=True):
        self.pending = False
        self.error = '' if success else text
        if self.question:
            self.draft = '' if success else self.question
        if success:
            self.partial = ''
            if self.question:
                self.exchanges.append((self.question, text))
            else:
                self.answer = text
            self.question = ''
