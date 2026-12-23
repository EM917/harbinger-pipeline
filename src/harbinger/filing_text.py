"""
The complete text of a filing's main document.

Not from edgartools' Filing.text(): that draws tables with columns, which cuts long cells
after 500 characters, mixes the lines of cells that stand side by side, and can leave out
words next to a heading. Companies often put a whole report into one table, so a contract
could be missing. This uses the plain text function of edgartools instead, and gives every
paragraph and every table cell its own line.
"""

from __future__ import annotations

import re

# Tags that only HTML has. Old plain text filings mark tables with <TABLE>, <CAPTION>, <S> and <C>.
HTML_TAG = re.compile(
    r"(?i)<(?:html|head|title|body|div|span|p|br|hr|font|center|h[1-6]|[ou]l|li|t[dhr])(?:\s+[\w:-]+\s*=[^<>]*|\s*/?)>"
    r"|</(?:a|b|em|i|strong|su[bp]|u)>")
COMMENT = re.compile(r"(?s)<!--.*?-->")
# The title and the XBRL header are not on the page. The other tags go because the parser
# stops at the first </html>, and some filings have text after it.
OUTSIDE = re.compile(r"(?is)<(title|ix:header)\b.*?</\1\s*>|</?(?:html|head|body)\b[^>]*>")
BLOCK = re.compile(
    r"(?i)(?=</?(?:address|article|blockquote|br|caption|center|d[dlt]|div|h[1-6r]|li|[ou]l|p|pre|section|t[dhr]|table)\b)")
NEW_PAGE = "\ue000"  # a line of its own where a page ends or a line is drawn. Unicode gives this character no meaning
PAGE_END = re.compile(r"(?i)(?=<(?:hr\b|\w[^<>]*\bbreak-(?:before|after)\s*:\s*(?:always|page)\b))")
# "2", "- 2 -" or "Page 2 of 5" there. Only between a word and a word, because other numbers are more likely amounts.
_NUMBER = r"(?:(?:page )?[-\u2013\u2014 ]*\d{1,3}(?: of \d{1,3})?[-\u2013\u2014 ]*\n)?"
PAGE_NUMBER = re.compile(rf"(?i)(?<=[^\W\d_]|[,&/-])\n{_NUMBER}(?:{NEW_PAGE}\n{_NUMBER})+(?=[^\W\d_])")
INVISIBLE = re.compile("[\u00ad\u200b-\u200d\u2060\ufeff]")  # soft hyphens and spaces without width, also inside words
END = "END-OF-FILING"


def html_text(html: str) -> str:
    """Every word of an HTML document in order, one line for each paragraph or table cell.

    Only a page number that would split a sentence is left out: "a Supply 2 Agreement".
    """
    from edgar.documents.utils.html_utils import html_to_text, terminate_unclosed_comments

    html = OUTSIDE.sub(" ", COMMENT.sub("", terminate_unclosed_comments(html)))
    html = PAGE_END.sub(f"\n{NEW_PAGE}\n", " ".join(html.split()))
    text = html_to_text(BLOCK.sub("\n", html) + "\n" + END).rstrip()
    if not text.endswith(END):  # the parser can give up without an error, for example on very deep nesting
        raise ValueError("the document could be read only in part")
    lines = (" ".join(line.split()) for line in INVISIBLE.sub("", text.removesuffix(END)).split("\n"))
    text = PAGE_NUMBER.sub("\n", "\n".join(line for line in lines if line))
    return "\n".join(line for line in text.split("\n") if line != NEW_PAGE)


def submission_text(submission: str) -> str:
    """The text of the main document in a filing's complete .txt file. Empty if it has none, like a PDF."""
    from edgar.sgml import FilingSGML

    filing = FilingSGML.from_text(submission)
    document = filing.attachments.primary_html_document  # despite its name, this can be plain text or a PDF
    content = document and document.content
    if isinstance(content, str) and (document.normalized_extension in (".htm", ".html") or HTML_TAG.search(content)):
        return html_text(content)
    return filing.text() or ""
