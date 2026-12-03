import json
import os
import re
from typing import Any, List
import fitz
from docx import Document
from dotenv import load_dotenv
from groq import Groq
from pydantic import BaseModel, Field


# Environment #

load_dotenv()

DEFAULT_MODEL = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")
FALLBACK_MODEL = "openai/gpt-oss-120b"
_client = None


def get_groq_client() -> Groq:
    """Lazily initialize Groq client so serverless cold imports never fail without env vars."""
    global _client
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError(
            "GROQ_API_KEY is not configured. Add GROQ_API_KEY in your environment variables (or Vercel Project Settings)."
        )
    if _client is None:
        _client = Groq(api_key=api_key)
    return _client


# Pydantic Models (Universal Multi-Domain Schema) #

class Experience(BaseModel):
    company: str = ""
    role: str = ""
    duration: str = ""
    description: str = ""
    skills_used: List[str] = Field(default_factory=list)


class Education(BaseModel):
    degree: str = ""
    institution: str = ""
    year: str = ""
    score: str = ""


class Resume(BaseModel):
    name: str = ""
    email: str = ""
    phone: str = ""
    location: str = ""
    detected_field: str = "General Professional"
    detected_role: str = ""
    summary: str = ""
    total_experience_years: float = 0.0
    skills: List[str] = Field(default_factory=list)
    education: List[Education] = Field(default_factory=list)
    experience: List[Experience] = Field(default_factory=list)
    projects: List[str] = Field(default_factory=list)
    certifications: List[str] = Field(default_factory=list)
    achievements: List[str] = Field(default_factory=list)


# Resume Readers (Supports Multi-Column PDFs, DOCX Paragraphs + Tables + Headers, and TXT) #

def read_pdf(filepath: str) -> str:
    """Read a PDF file cleanly across single-column and multi-column layouts."""
    chunks: List[str] = []
    with fitz.open(filepath) as document:
        for page in document:
            try:
                page_text = page.get_text("text", sort=True)
            except Exception:
                page_text = page.get_text()
            if page_text:
                chunks.append(page_text)
    return "\n".join(chunks).strip()


def _collect_table_lines(table) -> List[str]:
    lines: List[str] = []
    seen_cells = set()
    for row in table.rows:
        row_parts: List[str] = []
        for cell in row.cells:
            # Avoid duplicate text from merged DOCX cells
            cell_id = id(cell._tc)
            if cell_id in seen_cells:
                continue
            seen_cells.add(cell_id)
            cell_text = " ".join(p.text.strip() for p in cell.paragraphs if p.text.strip())
            for nested in cell.tables:
                nested_lines = _collect_table_lines(nested)
                if nested_lines:
                    cell_text = (cell_text + " " + " | ".join(nested_lines)).strip()
            if cell_text:
                row_parts.append(cell_text)
        if row_parts:
            lines.append(" | ".join(row_parts))
    return lines


def read_docx(filepath: str) -> str:
    """Read a DOCX file including headers, body paragraphs, and table-based resume layouts."""
    document = Document(filepath)
    parts: List[str] = []

    # 1. Extract header/footer contact banners (very common in modern resume templates)
    for section in document.sections:
        for hdr in (section.header, section.first_page_header):
            if hdr:
                for p in hdr.paragraphs:
                    if p.text and p.text.strip():
                        parts.append(p.text.strip())
                for tbl in hdr.tables:
                    parts.extend(_collect_table_lines(tbl))

    # 2. Extract body paragraphs
    for paragraph in document.paragraphs:
        if paragraph.text and paragraph.text.strip():
            parts.append(paragraph.text.strip())

    # 3. Extract tables (crucial for academic, teaching, govt, commerce & 2-column resumes)
    for table in document.tables:
        parts.extend(_collect_table_lines(table))

    # Deduplicate consecutive identical lines while preserving order
    deduped: List[str] = []
    for line in parts:
        if not deduped or deduped[-1] != line:
            deduped.append(line)

    return "\n".join(deduped).strip()


def read_txt(filepath: str) -> str:
    with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
        return f.read().strip()


def read_resume(filepath: str) -> str:
    """Read a resume based on its file extension (.pdf, .docx, .txt)."""
    low = filepath.lower()
    if low.endswith(".pdf"):
        return read_pdf(filepath)
    if low.endswith(".docx"):
        return read_docx(filepath)
    if low.endswith(".txt"):
        return read_txt(filepath)
    raise ValueError("Unsupported file format. Only PDF, DOCX, and TXT files are supported.")


def _extract_json_dict(raw_text: str) -> dict:
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", raw_text or "").strip()
    cleaned = re.sub(r"```(?:json)?", "", cleaned).strip()

    start = cleaned.find("{")
    if start != -1:
        depth = 0
        in_str = False
        escape = False
        for j in range(start, len(cleaned)):
            ch = cleaned[j]
            if escape:
                escape = False
                continue
            if ch == "\\" and in_str:
                escape = True
                continue
            if ch == '"':
                in_str = not in_str
                continue
            if in_str:
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    candidate = re.sub(r",\s*([}\]])", r"\1", cleaned[start : j + 1])
                    try:
                        return json.loads(candidate)
                    except Exception:
                        break

    fallback = re.sub(r",\s*([}\]])", r"\1", cleaned.replace("\n", " "))
    return json.loads(fallback)


def _coerce_str_list(items: Any) -> List[str]:
    if not isinstance(items, list):
        return []
    out: List[str] = []
    for it in items:
        if isinstance(it, str) and it.strip():
            out.append(it.strip())
        elif isinstance(it, dict):
            title = str(it.get("title") or it.get("name") or it.get("project") or "").strip()
            desc = str(it.get("description") or it.get("details") or "").strip()
            combined = f"{title}: {desc}" if (title and desc) else (title or desc)
            if combined:
                out.append(combined)
    return out


# Universal Resume Parser #

def parse_resume(resume_text: str) -> Resume:
    """
    Parse ANY resume (Teaching, Software/Frontend/Backend/Full-Stack, Healthcare,
    Finance/Commerce, Arts/Design, Marketing, Core Engineering, Law, Govt, Freshers,
    English or Hindi/Bilingual) into a validated Resume object.
    """
    if not resume_text or not resume_text.strip():
        raise ValueError("No readable text could be extracted from this file. Please upload a text-based PDF or DOCX resume.")

    client = get_groq_client()
    system_prompt = """You are an expert universal HR specialist and multi-industry resume parser.
The resume may belong to ANY field or career stage — e.g., School/College Teacher, Professor, Frontend/Backend/Full-Stack Software Engineer, Data/AI Specialist, Doctor/Nurse/Pharmacist, Chartered Accountant/Finance/Commerce, Marketing/Sales, Graphic/UI Designer, Civil/Mechanical/Electrical Engineer, HR, Law, Government/Public Service, Hospitality, Arts, or a Student/Fresher.
It may be written in English, Hindi (Devanagari), or Bilingual format, and in any layout or pace.

Extract ONLY factual information present in the resume into the exact JSON schema below.
Return ONLY valid JSON with no extra commentary:

{
  "name": "Full name of candidate",
  "email": "Email if present else empty string",
  "phone": "Phone number if present else empty string",
  "location": "City, State/Country if mentioned else empty string",
  "detected_field": "Broad domain (e.g. 'Education & Teaching', 'Software & Full Stack Development', 'Backend Development', 'Frontend Development', 'Data & AI', 'Finance & Accounting', 'Healthcare & Nursing', 'Marketing & Sales', 'Design & Creative', 'Core Engineering', 'Human Resources', 'Operations & Management', 'Law & Administration')",
  "detected_role": "Best-fit primary role title based on the resume (e.g. 'Secondary School Teacher', 'Full Stack Developer', 'Accountant', 'Clinical Nurse', 'Marketing Executive')",
  "summary": "Candidate's career objective or professional summary from the resume (or concise 1-sentence factual synthesis if none explicitly titled)",
  "total_experience_years": 0,
  "skills": ["Extract ALL relevant domain skills, subject expertise, methodologies, tools, software, languages, or soft skills mentioned"],
  "education": [
    {
      "degree": "Degree / Diploma / Board (e.g. B.Ed, M.A. English, B.Tech CSE, B.Com, MBBS)",
      "institution": "School / College / University name",
      "year": "Graduation year or duration",
      "score": "CGPA / Percentage / Grade if mentioned"
    }
  ],
  "experience": [
    {
      "company": "Organization / School / Hospital / Company name",
      "role": "Job / Teaching / Internship / Clinical / Volunteer title",
      "duration": "Dates or duration",
      "description": "Key responsibilities and impact",
      "skills_used": ["Relevant skills applied in this role"]
    }
  ],
  "projects": ["Include technical projects, academic research, teaching portfolios/initiatives, case studies, clinical rotations, campaigns, or key practical work"],
  "certifications": ["Certifications, teaching eligibility tests (e.g. CTET/TET/NET), licenses, courses, or diplomas"],
  "achievements": ["Awards, honours, publications, workshops conducted/attended, extracurricular leadership, or spoken languages"]
}

RULES:
- Never invent fake companies, degrees, or skills not supported by the text.
- Estimate total_experience_years as a number (e.g. 0 for freshers/students, 1.5, 4, etc.).
- Return strictly valid JSON."""

    last_err = None
    for model_name in (DEFAULT_MODEL, FALLBACK_MODEL, "openai/gpt-oss-20b"):
        try:
            sys_content = system_prompt + ("\n/no_think" if "qwen" in model_name.lower() else "")
            completion = client.chat.completions.create(
                model=model_name,
                temperature=0,
                max_tokens=4096,
                messages=[
                    {"role": "system", "content": sys_content},
                    {"role": "user", "content": resume_text[:18000]},
                ],
            )
            raw_response = completion.choices[0].message.content or ""
            data = _extract_json_dict(raw_response)
            if not isinstance(data, dict):
                raise ValueError("LLM did not return a JSON object.")

            # Normalize fields defensively so diverse LLM outputs never fail Pydantic validation
            try:
                data["total_experience_years"] = max(0.0, round(float(data.get("total_experience_years") or 0), 1))
            except (TypeError, ValueError):
                data["total_experience_years"] = 0.0

            data["skills"] = _coerce_str_list(data.get("skills"))
            data["projects"] = _coerce_str_list(data.get("projects"))
            data["certifications"] = _coerce_str_list(data.get("certifications"))
            data["achievements"] = _coerce_str_list(data.get("achievements"))

            raw_exp = data.get("experience")
            norm_exp = []
            if isinstance(raw_exp, list):
                for e in raw_exp:
                    if isinstance(e, dict):
                        norm_exp.append({
                            "company": str(e.get("company") or e.get("organization") or e.get("institution") or ""),
                            "role": str(e.get("role") or e.get("title") or e.get("position") or ""),
                            "duration": str(e.get("duration") or e.get("dates") or e.get("period") or ""),
                            "description": str(e.get("description") or e.get("responsibilities") or ""),
                            "skills_used": _coerce_str_list(e.get("skills_used")),
                        })
            data["experience"] = norm_exp

            raw_edu = data.get("education")
            norm_edu = []
            if isinstance(raw_edu, list):
                for ed in raw_edu:
                    if isinstance(ed, dict):
                        norm_edu.append({
                            "degree": str(ed.get("degree") or ed.get("qualification") or ed.get("course") or ""),
                            "institution": str(ed.get("institution") or ed.get("university") or ed.get("college") or ed.get("school") or ""),
                            "year": str(ed.get("year") or ed.get("duration") or ""),
                            "score": str(ed.get("score") or ed.get("grade") or ed.get("cgpa") or ""),
                        })
                    elif isinstance(ed, str) and ed.strip():
                        norm_edu.append({"degree": ed.strip(), "institution": "", "year": "", "score": ""})
            data["education"] = norm_edu

            for str_key in ("name", "email", "phone", "location", "detected_field", "detected_role", "summary"):
                data[str_key] = str(data.get(str_key) or "").strip()

            if not data["detected_field"]:
                data["detected_field"] = "General Professional"

            return Resume(**data)
        except Exception as e:
            last_err = e
            continue

    raise ValueError(f"Failed to parse resume: {last_err}")


def main():
    resume_files = [
        ("PDF", "resumes/resume1.pdf"),
        ("DOCX", "resumes/resume3.docx"),
    ]
    for file_type, filepath in resume_files:
        if not os.path.exists(filepath):
            continue
        print("=" * 70)
        print(f"PARSED {file_type} RESUME")
        print("=" * 70)
        try:
            resume_text = read_resume(filepath)
            parsed_resume = parse_resume(resume_text)
            print(parsed_resume.model_dump_json(indent=2))
        except Exception as e:
            print(f"Error: {e}")


if __name__ == "__main__":
    main()
