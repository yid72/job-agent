from pathlib import Path

from docx import Document
from pypdf import PdfReader

SUPPORTED = {".pdf", ".docx", ".txt"}


def find_resume(resume_dir: Path) -> Path:
    """Pick the most recently modified resume in the folder."""
    if not resume_dir.exists():
        raise FileNotFoundError(f"Resume directory does not exist: {resume_dir}")
    candidates = [
        f for f in resume_dir.iterdir()
        if f.is_file() and f.suffix.lower() in SUPPORTED
    ]
    if not candidates:
        raise FileNotFoundError(
            f"No resume found in {resume_dir}. Supported formats: {sorted(SUPPORTED)}"
        )
    return max(candidates, key=lambda f: f.stat().st_mtime)


def extract_text(path: Path) -> str:
    match path.suffix.lower():
        case ".pdf":
            reader = PdfReader(path)
            return "\n".join(page.extract_text() or "" for page in reader.pages)
        case ".docx":

            doc = Document(str(path))
            return "\n".join(p.text for p in doc.paragraphs)
        case ".txt":
            return path.read_text(encoding="utf-8")
        case _:
            raise ValueError(f"Unsupported format: {path.suffix}")


def load_resume(resume_dir: Path) -> tuple[str, str]:
    """Returns (filename, text)."""
    path = find_resume(resume_dir)
    text = extract_text(path).strip()
    if not text:
        raise ValueError(f"Resume {path.name} appears to be empty")
    return path.name, text