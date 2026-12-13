"""Values read at request time, from the host editor or shared local files."""

from collections.abc import Callable
from dataclasses import dataclass

from . import prompt_path
from .core import PromptFile

MODELS = ('deepseek-flash', 'deepseek-v4-pro')


def read_prompt(name):
    try:
        return PromptFile(prompt_path(name)).read()
    except (OSError, UnicodeError) as exc:
        raise ValueError(f'无法读取学习提示词 {name}。') from exc


@dataclass(frozen=True)
class LearningSettings:
    model: Callable[[], str]
    key: Callable[[], str]
    prompt: Callable[[str], str] = read_prompt
