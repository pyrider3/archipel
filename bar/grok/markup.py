"""Chat text to Pango markup: the Markdown that bots really write (bold, italics, code, headings, lists, links, quotes)."""
import re

_INLINE = re.compile(r'(`+)(.+?)\1|\*\*(.+?)\*\*|__(.+?)__|~~(.+?)~~|\[([^\]\n]+)\]\((https?://[^)\s]+)\)'
                     r'|(?<![\w*])\*(?![\s*])([^*\n]+?)(?<!\s)\*(?![\w*])|(?<!\w)_(?![\s_])([^_\n]+?)(?<!\s)_(?!\w)')


def escape(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def inline(s):
    out, at = [], 0
    for m in _INLINE.finditer(s):
        out.append(escape(s[at:m.start()]))
        at = m.end()
        if m[2] is not None:
            out.append('<span font_family="monospace" size="92%%">%s</span>' % escape(m[2]))
        elif m[3] is not None or m[4] is not None:
            out.append('<b>%s</b>' % inline(m[3] or m[4]))
        elif m[5] is not None:
            out.append('<s>%s</s>' % inline(m[5]))
        elif m[6] is not None:
            out.append('<u>%s</u>' % inline(m[6]))
        else:
            out.append('<i>%s</i>' % inline(m[8] or m[9]))
    return ''.join(out + [escape(s[at:])])


def markup(text):
    out, code = [], False
    for line in text.replace('\t', '    ').split('\n'):
        if line.lstrip().startswith('```'):
            code = not code
            continue
        if code:
            out.append('<span font_family="monospace" size="90%%">%s</span>' % escape(line))
            continue
        if re.fullmatch(r'\s*\|?[\s:|-]*---[\s:|-]*\|?\s*', line):          # a rule, or the line below a table's head
            if '|' not in line:
                out.append('<span alpha="45%">────────</span>')
            continue
        m = re.match(r'(#{1,6})\s+(.*)', line)
        if m:
            out.append('<span size="%d%%"><b>%s</b></span>' % (max(100, 122 - 6 * len(m[1])), inline(m[2].rstrip('# '))))
            continue
        m = re.match(r'(\s*)[-*+]\s+(.*)', line)
        if m:
            box = re.match(r'\[([ xX])\]\s+(.*)', m[2])
            out.append(m[1] + (('☑ ' if box[1] != ' ' else '☐ ') + inline(box[2]) if box else '• ' + inline(m[2])))
            continue
        m = re.match(r'\s*>\s?(.*)', line)
        if m:
            out.append('<span alpha="70%%">▏%s</span>' % inline(m[1]))
            continue
        out.append(inline(line))
    return '\n'.join(out).strip('\n')
