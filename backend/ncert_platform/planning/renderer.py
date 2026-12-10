"""HTML + KaTeX, PDF (PyMuPDF Story), and DOCX (python-docx) renderers for LessonPlan JSON."""

from __future__ import annotations

import html
import io
from typing import Any

from docx import Document
import pymupdf


def _esc(val: Any) -> str:
    return html.escape(str(val or ""))


def render_lesson_html(plan: dict[str, Any]) -> str:
    meta = plan.get("metadata", {})
    stages_html = ""
    for st in plan.get("lesson_stages", []):
        t_actions = "".join(f"<li>{_esc(a)}</li>" for a in st.get("teacher_actions", []))
        s_actions = "".join(f"<li>{_esc(a)}</li>" for a in st.get("student_actions", []))
        qs = "".join(f"<li>{_esc(q)}</li>" for q in st.get("questions", []))
        stages_html += f"""
        <section class="stage">
          <h3>{_esc(st.get('stage'))} <span class="badge">{_esc(st.get('duration_minutes'))} min</span></h3>
          <div class="cols">
            <div><h4>Teacher Actions</h4><ul>{t_actions}</ul></div>
            <div><h4>Student Actions</h4><ul>{s_actions}</ul></div>
          </div>
          {f'<h4>Key Questions</h4><ul>{qs}</ul>' if qs else ''}
        </section>
        """

    objectives = "".join(f"<li>{_esc(o)}</li>" for o in plan.get("learning_objectives", []))
    prereqs = "".join(f"<li>{_esc(p)}</li>" for p in plan.get("prerequisites", []))
    misconceptions = "".join(f"<li>{_esc(m)}</li>" for m in plan.get("anticipated_misconceptions", []))
    refs = "".join(
        f"<li><strong>Page {_esc(r.get('page_number'))}</strong> (<code>{_esc(r.get('element_id'))}</code>): {_esc(r.get('excerpt'))}</li>"
        for r in plan.get("source_references", [])
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>{_esc(meta.get('topic'))} — Class {_esc(meta.get('class_grade'))} {_esc(meta.get('subject'))}</title>
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.css" />
  <script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.js"></script>
  <script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/contrib/auto-render.min.js"
    onload="renderMathInElement(document.body);"></script>
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; max-width: 860px; margin: 2rem auto; padding: 0 1.25rem; color: #1e293b; line-height: 1.55; }}
    header {{ border-bottom: 2px solid #0f172a; padding-bottom: 0.75rem; margin-bottom: 1.5rem; }}
    .meta {{ color: #475569; font-size: 0.95rem; }}
    .badge {{ background: #e2e8f0; color: #0f172a; padding: 2px 8px; border-radius: 999px; font-size: 0.8rem; margin-left: 0.5rem; }}
    .stage {{ border: 1px solid #cbd5e1; border-radius: 8px; padding: 1rem 1.25rem; margin-bottom: 1rem; }}
    .cols {{ display: grid; grid-template-columns: 1fr 1fr; gap: 1rem; }}
    h1 {{ margin: 0 0 0.25rem; font-size: 1.65rem; }}
    h2 {{ font-size: 1.15rem; margin-top: 1.5rem; color: #0f172a; }}
    h3 {{ margin-top: 0; }}
    h4 {{ margin-bottom: 0.25rem; font-size: 0.9rem; color: #334155; }}
    @media print {{ body {{ margin: 0; }} .stage {{ break-inside: avoid; }} }}
  </style>
</head>
<body>
  <header>
    <h1>{_esc(meta.get('topic'))}</h1>
    <div class="meta">
      Class {_esc(meta.get('class_grade'))} &middot; {_esc(meta.get('subject'))} &middot;
      {_esc(meta.get('book_title'))} ({_esc(meta.get('chapter_code'))}) &middot;
      {_esc(meta.get('duration_minutes'))} min &middot; Method: {_esc(meta.get('pedagogy_method'))}
    </div>
  </header>
  <h2>Learning Objectives</h2><ul>{objectives}</ul>
  {f'<h2>Prerequisites</h2><ul>{prereqs}</ul>' if prereqs else ''}
  {f'<h2>Anticipated Misconceptions</h2><ul>{misconceptions}</ul>' if misconceptions else ''}
  <h2>Lesson Sequence</h2>
  {stages_html}
  <h2>NCERT Source References</h2><ul>{refs}</ul>
</body>
</html>"""


def render_lesson_pdf(plan: dict[str, Any]) -> bytes:
    """Render LessonPlan JSON to an A4 PDF using PyMuPDF Story."""
    meta = plan.get("metadata", {})
    body_parts = [
        f"<h1>{_esc(meta.get('topic'))}</h1>",
        f"<p><b>Class {_esc(meta.get('class_grade'))} &middot; {_esc(meta.get('subject'))} &middot; "
        f"{_esc(meta.get('book_title'))} ({_esc(meta.get('chapter_code'))}) &middot; "
        f"{_esc(meta.get('duration_minutes'))} min</b></p>",
        "<h2>Learning Objectives</h2><ul>"
        + "".join(f"<li>{_esc(o)}</li>" for o in plan.get("learning_objectives", []))
        + "</ul>",
    ]
    if plan.get("prerequisites"):
        body_parts.append(
            "<h2>Prerequisites</h2><ul>"
            + "".join(f"<li>{_esc(p)}</li>" for p in plan["prerequisites"])
            + "</ul>"
        )
    body_parts.append("<h2>Lesson Sequence</h2>")
    for st in plan.get("lesson_stages", []):
        body_parts.append(f"<h3>{_esc(st.get('stage'))} ({_esc(st.get('duration_minutes'))} min)</h3>")
        body_parts.append("<p><b>Teacher:</b> " + "; ".join(_esc(a) for a in st.get("teacher_actions", [])) + "</p>")
        body_parts.append("<p><b>Students:</b> " + "; ".join(_esc(a) for a in st.get("student_actions", [])) + "</p>")
    body_parts.append(
        "<h2>NCERT Source References</h2><ul>"
        + "".join(
            f"<li>Page {_esc(r.get('page_number'))}: {_esc(r.get('excerpt'))}</li>"
            for r in plan.get("source_references", [])
        )
        + "</ul>"
    )
    story_html = f"<html><body>{''.join(body_parts)}</body></html>"
    buf = io.BytesIO()
    mediabox = pymupdf.paper_rect("a4")
    where = mediabox + (36, 36, -36, -36)
    story = pymupdf.Story(html=story_html)
    writer = pymupdf.DocumentWriter(buf)
    more = True
    while more:
        device = writer.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(device, None)
        writer.end_page()
    writer.close()
    return buf.getvalue()


def render_lesson_docx(plan: dict[str, Any]) -> bytes:
    """Render LessonPlan JSON to an editable Word (.docx) document."""
    doc = Document()
    meta = plan.get("metadata", {})
    doc.add_heading(str(meta.get("topic", "Lesson Plan")), level=0)
    doc.add_paragraph(
        f"Class {meta.get('class_grade')} | {meta.get('subject')} | "
        f"{meta.get('book_title')} ({meta.get('chapter_code')}) | "
        f"{meta.get('duration_minutes')} min | Method: {meta.get('pedagogy_method')}"
    )

    doc.add_heading("Learning Objectives", level=1)
    for obj in plan.get("learning_objectives", []):
        doc.add_paragraph(str(obj), style="List Bullet")

    if plan.get("prerequisites"):
        doc.add_heading("Prerequisites", level=1)
        for p in plan["prerequisites"]:
            doc.add_paragraph(str(p), style="List Bullet")

    doc.add_heading("Lesson Sequence", level=1)
    for st in plan.get("lesson_stages", []):
        doc.add_heading(f"{st.get('stage')} ({st.get('duration_minutes')} min)", level=2)
        doc.add_paragraph("Teacher Actions: " + "; ".join(str(x) for x in st.get("teacher_actions", [])))
        doc.add_paragraph("Student Actions: " + "; ".join(str(x) for x in st.get("student_actions", [])))
        if st.get("questions"):
            doc.add_paragraph("Questions: " + "; ".join(str(x) for x in st["questions"]))

    doc.add_heading("NCERT Source References", level=1)
    for ref in plan.get("source_references", []):
        doc.add_paragraph(
            f"Page {ref.get('page_number')} [{ref.get('element_id')}]: {ref.get('excerpt')}",
            style="List Bullet",
        )

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
