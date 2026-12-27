import logfire
from app.config import settings

def parse_office(file_path: str):
    """
    Parses Office documents (.docx, .pptx) using the Unstructured library.
    Unlike PDFs, these formats are structured and lightweight, so they are processed locally.
    """
    if settings.LOCAL_RAG:
        if file_path.lower().endswith(".docx"):
            from docx import Document
            doc = Document(file_path)
            parts = [p.text for p in doc.paragraphs]
            parts.extend(" | ".join(c.text for c in row.cells)
                         for table in doc.tables for row in table.rows)
        else:
            from pptx import Presentation
            parts = [shape.text for slide in Presentation(file_path).slides
                     for shape in slide.shapes if shape.has_text_frame]
        return "\n\n".join(p.strip() for p in parts if p.strip())
    from unstructured.partition.auto import partition
    with logfire.span("Office Document Parsing", filename=file_path):
        try:
            # Unstructured automatically detects if it's docx or pptx
            elements = partition(filename=file_path)
            full_text = "\n".join([str(el) for el in elements])
            
            if not full_text.strip():
                logfire.warning(f"Unstructured returned empty text for {file_path}")
            else:
                logfire.info(f"Successfully parsed {len(full_text)} characters")

            return full_text
        except Exception as e:
            logfire.error(f"Office Parse Failed: {e}")
            raise e
