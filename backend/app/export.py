import io
from docx import Document
from docx.shared import Pt, Inches


def letter_to_docx(text: str) -> bytes:
    doc = Document()
    for s in doc.sections:
        s.left_margin = s.right_margin = s.top_margin = s.bottom_margin = Inches(1)
    st = doc.styles["Normal"]
    st.font.name, st.font.size = "Times New Roman", Pt(12)
    for block in text.strip().split("\n\n"):
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(8)
        lines = block.split("\n")
        for i, line in enumerate(lines):
            run = p.add_run(line)
            if line.startswith("Subject:"):
                run.bold = True
            if i < len(lines) - 1:
                run.add_break()
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
