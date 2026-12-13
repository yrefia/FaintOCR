"""Selection helpers for the editable JSON response in the Demo inspector."""

from PySide6.QtGui import QColor, QTextCursor
from PySide6.QtWidgets import QTextEdit

from ia_learning_core.core import utf16_offsets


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


def highlight_ranges(editor, raw, ranges):
    selections = []
    offsets = utf16_offsets(raw)
    for start, end in ranges:
        selection = QTextEdit.ExtraSelection()
        selection.cursor = range_cursor(editor, offsets, start, end)
        selection.format.setBackground(QColor('#665128'))
        selection.format.setForeground(QColor('#fff1bc'))
        selections.append(selection)
    editor.setExtraSelections(selections)
    if selections:
        editor.setTextCursor(selections[0].cursor)
        editor.setFocus()
        editor.ensureCursorVisible()
