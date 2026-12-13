"""IA 共享学习逻辑、固定提示词与可选 Qt 标注视图。

导入本包和 core 不会加载 Qt。
"""
from hashlib import sha256
from importlib import metadata
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

PACKAGE_ROOT = Path(__file__).resolve().parent
# 包内提示词是默认值：源码检出时它本身就是可编辑、可提交的工作副本。
PROMPT_ROOT = PACKAGE_ROOT / 'prompts'
USER_PROMPT_ROOT = Path(os.environ.get('APPDATA') or Path.home() / '.config') / 'IA' / 'ia-learning-core' / 'prompts'
PROMPT_DIR_ENV = 'IA_PROMPT_DIR'
PROMPT_NAMES = ('annotation.txt', 'explanation.txt', 'detail.txt', 'followup.txt')


def is_source_checkout():
    """True when the package sits inside a Git work tree, so prompt edits stay versioned."""
    return (PACKAGE_ROOT.parents[1] / '.git').exists()


def application_version():
    """Source builds read VERSION. Wheels expose the same value as package metadata."""
    source = PACKAGE_ROOT.parents[1] / 'VERSION'
    if is_source_checkout() and source.is_file():
        return source.read_text(encoding='utf-8').strip()
    try:
        return metadata.version('ia-learning-core')
    except metadata.PackageNotFoundError:
        return source.read_text(encoding='utf-8').strip() if source.is_file() else ''


def prompt_dir():
    """Directory holding the editable prompt files.

    ``IA_PROMPT_DIR`` wins; a source checkout keeps editing the versioned copies;
    an installed package uses a per-user directory seeded from the packaged defaults.
    """
    override = os.environ.get(PROMPT_DIR_ENV, '').strip()
    if override:
        return Path(override)
    return PROMPT_ROOT if is_source_checkout() else USER_PROMPT_ROOT


def _write_default(path, text):
    temp = None
    try:
        with NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as out:
            temp = Path(out.name)
            out.write(text)
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def prompt_path(name):
    """Share editable defaults. Upgrade an installed copy only if it is still pristine."""
    if Path(name).name != name:
        raise ValueError('提示词名称不能包含路径分隔符。')
    if name not in PROMPT_NAMES:
        raise ValueError(f'未知提示词：{name}')
    directory = prompt_dir()
    path = directory / name
    if directory == PROMPT_ROOT:
        return path

    custom_dir = bool(os.environ.get(PROMPT_DIR_ENV, '').strip())
    if custom_dir and path.is_file():
        return path
    directory.mkdir(parents=True, exist_ok=True)
    default = (PROMPT_ROOT / name).read_text(encoding='utf-8-sig')
    if custom_dir:
        _write_default(path, default)
        return path

    # Only a hash of the last shipped default is recorded. Unknown legacy
    # copies and any local edits are kept, even when another app upgrades.
    stamp = path.with_suffix('.default.sha256')
    known = stamp.read_text(encoding='utf-8').strip() if stamp.is_file() else None
    current = path.read_text(encoding='utf-8-sig') if path.is_file() else None
    if current != default:
        if current is not None and sha256(current.encode()).hexdigest() != known:
            return path
        _write_default(path, default)
    digest = sha256(default.encode()).hexdigest()
    if known != digest:
        _write_default(stamp, digest)
    return path
