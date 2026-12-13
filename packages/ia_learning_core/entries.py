"""Typeset validated dictionary and grammar fields without interpreting model markup."""

import re

from PySide6.QtGui import (
    QColor,
    QFont,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextFormat,
    QTextLength,
    QTextTableFormat,
)

MARKS = {'T': '及物', 'I': '不及物', 'C': '可数', 'U': '不可数'}


def grammar_label(pos):
    """Keep dictionary abbreviations and gloss their grammatical marks for learners."""
    if any(word in pos for word in MARKS.values()):
        return pos
    marks = re.findall(r'\[([TICU ,/]+)\]', pos)
    meanings = [MARKS[letter] for group in marks for letter in group if letter in MARKS]
    return '  '.join(filter(None, (pos, ' / '.join(meanings))))


class EntryWriter:
    """Write a full or still-arriving entry to the transcript's current block."""

    def __init__(self, cursor, accent, *, title='', wide=False):
        self.cursor = cursor
        self.title = title
        self.wide = wide
        self.accent = accent
        self.secondary = QColor('#c6cadd')

    def line(self, gap=4, indent=0):
        block = QTextBlockFormat()
        block.setTopMargin(gap if self.cursor.position() else 0)
        block.setLeftMargin(indent)
        block.setLineHeight(115, QTextBlockFormat.ProportionalHeight.value)
        if self.cursor.atBlockStart():
            self.cursor.setBlockFormat(block)
        else:
            self.cursor.insertBlock(block)

    def write(self, text, color=None, *, bold=False, size=15):
        style = QTextCharFormat()
        style.setProperty(QTextFormat.FontPixelSize, size)
        if color:
            style.setForeground(color)
        if bold:
            style.setFontWeight(QFont.DemiBold)
        self.cursor.insertText(text, style)

    def pairs(self, label, pairs):
        if not pairs:
            return
        self.line(11)
        self.write(label, self.accent, bold=True, size=13)
        for index, pair in enumerate(pairs):
            self.line(7 if index else 3)
            self.write('•  ', self.accent)
            self.write(pair.get('en', ''), bold=label == '搭配', size=16)
            if pair.get('zh'):
                if self.wide and label == '搭配':
                    self.write('   ')
                else:
                    self.line(1, indent=15)
                self.write(pair['zh'], self.secondary, size=14)

    def columns(self, record, write_definition):
        """Keep bilingual examples alongside the definition on wide reading cards."""
        fmt = QTextTableFormat()
        fmt.setBorder(0)
        fmt.setCellSpacing(0)
        fmt.setCellPadding(4)
        fmt.setWidth(QTextLength(QTextLength.PercentageLength, 100))
        fmt.setColumnWidthConstraints([QTextLength(QTextLength.PercentageLength, w) for w in (48, 52)])
        table = self.cursor.insertTable(1, 2, fmt)
        self.cursor = table.cellAt(0, 0).firstCursorPosition()
        write_definition()
        self.cursor = table.cellAt(0, 1).firstCursorPosition()
        self.pairs('例句', record.get('examples'))
        self.cursor.movePosition(QTextCursor.End)

    def sense(self, sense):
        self.line(8)
        self.write('本句义', self.accent, bold=True)
        if sense.get('pos'):
            self.write('    ' + grammar_label(sense['pos']), self.secondary, size=14)
        if sense.get('ipa'):
            self.write('    美 ' + sense['ipa'], self.secondary, size=14)
        if sense.get('zh'):
            self.line(6)
            self.write(sense['zh'], bold=True, size=17)
        if sense.get('en'):
            self.line(2)
            self.write(sense['en'], size=16)
        self.pairs('搭配', sense.get('phrases'))

    def rule(self, section):
        self.line(8)
        self.write('本句规则', self.accent, bold=True, size=14)
        if section.get('name') and section['name'] != self.title:
            self.line(5)
            self.write(section['name'], bold=True, size=17)
        if section.get('rule'):
            self.line(6)
            self.write(section['rule'])
        if section.get('pattern'):
            self.line(8)
            self.write(section['pattern'], self.accent, bold=True)

    def render(self, entry):
        if 'grammar' in entry:
            record, write = entry['grammar'], self.rule
        else:
            record, write = entry['sense'], self.sense
        if self.wide:
            self.columns(record, lambda: write(record))
        else:
            write(record)
            self.pairs('例句', record.get('examples'))
