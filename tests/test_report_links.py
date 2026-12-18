"""Links in the rendered reports (`reports/scripts/md_to_pdf.py`).

Two faults, both found in the 18 December 2026 weekly report:

* **A link inside bold text was not parsed.** `parse_inline()` took
  `**[#664](url) ([#665](url)): ...**` as one bold run and printed the
  Markdown as it stood, so the PDF showed `[#664](https://...)` -- ten times in
  that edition, and in earlier ones too. A PDF viewer then turned the bare URL
  into a link of its own, closing bracket included, which answered 404.
* **No link in a PDF was clickable.** Links were deliberately rendered as
  tinted text in July (the Markdown carries the live links), but the reports
  are read as PDFs, and a viewer that guesses links from text guesses wrong.

The parser is shared with `md_to_docx.py`, so its runs are what is pinned;
the HTML is what Chrome prints, and an `<a href>` is what becomes a link
annotation in the PDF.
"""

import sys
from pathlib import Path

from conftest import KUANTORFLOW_PATH

sys.path.insert(0, str(Path(KUANTORFLOW_PATH) / "reports" / "scripts"))

import md_to_docx  # noqa: E402
import md_to_pdf  # noqa: E402

U1 = "https://github.com/Kuantor/ai_agent/issues/99"
U2 = "https://github.com/Kuantor/ai_agent/pull/101"
U3 = "https://github.com/Kuantor/kuantorflow/pull/669"
BOLD = f"**[ai_agent#99]({U1}) ([ai_agent#101]({U2}), [#669]({U3})).**"


def test_links_inside_bold_text_are_links():
    runs = md_to_docx.parse_inline(BOLD)

    links = [(r["text"], r["link"]) for r in runs if r.get("link")]
    assert links == [("ai_agent#99", U1), ("ai_agent#101", U2), ("#669", U3)]
    assert all(r.get("bold") for r in runs), "the whole span stays bold"
    assert not any("](" in r["text"] for r in runs), "no Markdown printed as text"


def test_links_inside_italic_text_are_links_too():
    runs = md_to_docx.parse_inline(f"*see [#669]({U3}) for more*")

    assert [(r["text"], r.get("link")) for r in runs if r.get("link")] == [("#669", U3)]
    assert all(r.get("italic") for r in runs)


def test_plain_bold_and_plain_links_are_unchanged():
    assert md_to_docx.parse_inline("**bold** and [x](u)") == [
        {"text": "bold", "bold": True}, {"text": " and "}, {"text": "x", "link": "u"}]


def test_a_link_in_the_pdf_is_a_real_link():
    html = md_to_pdf.runs_to_html(md_to_docx.parse_inline(BOLD))

    for url in (U1, U2, U3):
        assert f'href="{url}"' in html
    assert "](" not in html


def test_an_href_is_escaped():
    html = md_to_pdf.runs_to_html([{"text": "x", "link": 'https://e.x/?a=1&b="2"'}])

    assert 'href="https://e.x/?a=1&amp;b=&quot;2&quot;"' in html
