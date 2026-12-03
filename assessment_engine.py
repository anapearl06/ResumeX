import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
import time
import uuid
import zlib
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

# ── Universal Multi-Domain Catalogs & Configuration ──────────────────

SKILL_CATALOG = [
    # Technology & Software
    "Python", "Java", "JavaScript", "TypeScript", "React", "Node.js",
    "Express.js", "MongoDB", "SQL", "PostgreSQL", "HTML", "CSS",
    "Data Structures & Algorithms", "System Design", "Machine Learning",
    "Flask", "Docker", "Git",
    # Education & Teaching
    "Pedagogy & Classroom Management", "Curriculum & Lesson Planning",
    "Student Assessment & Evaluation", "Educational Psychology",
    # Business, Finance & Marketing
    "Financial Accounting & GST", "Business Communication",
    "Digital Marketing & SEO", "Excel & Data Reporting",
    "Human Resource Management", "Project Management",
    # Design, Healthcare & Core
    "UI/UX & Visual Design", "Clinical & Patient Care",
    "Research & Academic Writing",
]

ROLE_CATALOG = [
    # Software, Web & Data
    "Software Engineer",
    "Full Stack Developer",
    "Frontend Developer",
    "Backend Developer",
    "MERN Stack Developer",
    "Python Developer",
    "Data Analyst",
    "AI/ML Engineer",
    # Education & Academia
    "School Teacher (PRT / TGT / PGT)",
    "Assistant Professor / Lecturer",
    "Curriculum & Instructional Designer",
    "Academic Counselor",
    # Commerce, Business & Operations
    "Accountant / Financial Analyst",
    "Digital Marketing Specialist",
    "HR Executive / Recruiter",
    "Business / Operations Analyst",
    "Sales & Client Relations Executive",
    # Design, Healthcare & Core Engineering
    "Graphic / UI-UX Designer",
    "Registered Nurse / Healthcare Professional",
    "Civil / Mechanical / Electrical Engineer",
]

CODING_INDICATORS = {
    "python", "java", "javascript", "typescript", "react", "node", "node.js",
    "express", "express.js", "mongodb", "sql", "postgresql", "mysql", "html",
    "css", "c++", "cpp", "c#", "golang", "rust", "php", "ruby", "kotlin",
    "swift", "flutter", "django", "flask", "fastapi", "spring", "angular",
    "vue", "nextjs", "next.js", "docker", "kubernetes", "git", "aws",
    "data structures", "algorithms", "dsa", "dbms", "operating systems",
    "system design", "machine learning", "deep learning", "generative ai",
    "software engineer", "frontend", "backend", "full stack", "fullstack",
    "mern", "web developer", "mobile developer", "devops", "data scientist",
    "ai/ml", "programmer", "coder", "sde",
}

NON_CODING_ROLE_HINTS = {
    "teacher", "teaching", "professor", "lecturer", "educator", "faculty",
    "curriculum", "counselor", "school", "pedagogy", "b.ed", "m.ed", "ctet",
    "accountant", "accounting", "finance", "commerce", "audit", "tax", "gst",
    "tally", "ca ", "b.com", "m.com", "nurse", "nursing", "doctor", "medical",
    "clinical", "hospital", "pharmacist", "physiotherapist", "hr ",
    "human resource", "recruiter", "marketing", "seo", "content writer",
    "copywriter", "journalist", "sales", "lawyer", "legal", "advocate",
    "civil engineer", "mechanical engineer", "electrical engineer",
    "architect", "interior", "hospitality", "chef", "hotel", "operations",
    "graphic designer", "illustrator", "fine arts", "social worker",
}

ROUND_CONFIG = {
    1: {
        "name": "Round 1 — Basic Knowledge",
        "short": "Basic",
        "difficulty": "Basic",
        "description": "Core concepts, foundational terminology, principles, and domain basics.",
        "allowed_types": ["mcq", "true_false", "conceptual"],
        "non_coding_types": ["mcq", "true_false", "conceptual"],
        "unlock_threshold": 0,
        "difficulty_weight": 0.75,
    },
    2: {
        "name": "Round 2 — Intermediate Knowledge",
        "short": "Intermediate",
        "difficulty": "Intermediate",
        "description": "Conceptual depth, applied scenarios, multi-select, and analytical reasoning.",
        "allowed_types": ["mcq", "multi_select", "output_prediction", "scenario"],
        "non_coding_types": ["mcq", "multi_select", "scenario", "conceptual"],
        "unlock_threshold": 60,
        "difficulty_weight": 0.9,
    },
    3: {
        "name": "Round 3 — Advanced Knowledge",
        "short": "Advanced",
        "difficulty": "Advanced",
        "description": "Complex problem-solving, edge cases, trade-off analysis, and structured responses.",
        "allowed_types": ["multi_select", "debugging", "scenario", "short_answer"],
        "non_coding_types": ["multi_select", "scenario", "case_study", "short_answer"],
        "unlock_threshold": 60,
        "difficulty_weight": 1.0,
    },
    4: {
        "name": "Round 4 — Practical Assessment",
        "short": "Practical",
        "difficulty": "Practical",
        "description": "Hands-on domain tasks, practical case studies, coding/SQL (for tech), and resume deep-dives.",
        "allowed_types": ["coding", "sql", "debugging", "resume_project", "short_answer"],
        "non_coding_types": ["case_study", "scenario", "resume_project", "short_answer"],
        "unlock_threshold": 60,
        "difficulty_weight": 1.05,
    },
}

QUESTION_TYPE_LABELS = {
    "mcq": "Single Choice MCQ",
    "multi_select": "Multiple Select",
    "true_false": "True / False",
    "output_prediction": "Output Prediction",
    "debugging": "Code Debugging",
    "short_answer": "Short Answer",
    "scenario": "Scenario Based",
    "conceptual": "Conceptual",
    "case_study": "Practical Case Study",
    "sql": "SQL Query",
    "coding": "Coding Challenge",
    "resume_project": "Resume / Practical Work",
}

OBJECTIVE_TYPES = {"mcq", "true_false", "output_prediction", "multi_select"}
CODE_TYPES = {"coding", "sql", "debugging", "output_prediction"}
SUBJECTIVE_TYPES = {
    "short_answer", "scenario", "conceptual", "case_study",
    "debugging", "sql", "coding", "resume_project",
}


# ── Serverless Encrypted & Signed Token Helpers ──────────────────────

def _xor_stream(data: bytes, key: bytes, nonce: bytes) -> bytes:
    out = bytearray(len(data))
    counter = 0
    pos = 0
    while pos < len(data):
        block = hashlib.sha256(key + nonce + counter.to_bytes(4, "big")).digest()
        take = min(len(block), len(data) - pos)
        for i in range(take):
            out[pos + i] = data[pos + i] ^ block[i]
        pos += take
        counter += 1
    return bytes(out)


def seal_payload(secret: str, payload: dict) -> str:
    """Compress, encrypt, and HMAC-sign assessment state so Vercel serverless instances stay stateless & tamper-proof."""
    key = hashlib.sha256((secret or "resumex-key").encode("utf-8")).digest()
    nonce = secrets.token_bytes(12)
    raw = zlib.compress(json.dumps(payload, separators=(",", ":")).encode("utf-8"), level=6)
    cipher = _xor_stream(raw, key, nonce)
    body = nonce + cipher
    sig = hmac.new(key, body, hashlib.sha256).digest()[:16]
    return base64.urlsafe_b64encode(sig + body).decode("ascii")


def unseal_payload(secret: str, token: str) -> Optional[dict]:
    if not token or not isinstance(token, str):
        return None
    try:
        key = hashlib.sha256((secret or "resumex-key").encode("utf-8")).digest()
        decoded = base64.urlsafe_b64decode(token.encode("ascii"))
        if len(decoded) < 29:
            return None
        sig, body = decoded[:16], decoded[16:]
        expected = hmac.new(key, body, hashlib.sha256).digest()[:16]
        if not hmac.compare_digest(sig, expected):
            return None
        nonce, cipher = body[:12], body[12:]
        raw = zlib.decompress(_xor_stream(cipher, key, nonce))
        parsed = json.loads(raw.decode("utf-8"))
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


# ── Domain Detection & Language Helper ───────────────────────────────

def is_coding_domain(mode: str, skills: List[str], target_role: str, resume: Optional[dict]) -> bool:
    """Determine whether coding/SQL/debugging question types fit the candidate's domain."""
    if mode == "skill" and skills:
        joined_skills = " | ".join(s.lower() for s in skills)
        if any(nc in joined_skills for nc in NON_CODING_ROLE_HINTS):
            return False
        return any(ci in joined_skills for ci in CODING_INDICATORS)

    if mode in ("role", "custom") and target_role:
        low_role = target_role.lower()
        if any(nc in low_role for nc in NON_CODING_ROLE_HINTS):
            return False
        if any(ci in low_role for ci in CODING_INDICATORS):
            return True

    if resume and isinstance(resume, dict):
        field_text = f"{resume.get('detected_field', '')} {resume.get('detected_role', '')}".lower()
        if any(nc in field_text for nc in NON_CODING_ROLE_HINTS):
            return False
        if any(ci in field_text for ci in CODING_INDICATORS):
            return True
        res_skills = [str(s).lower() for s in (resume.get("skills") or [])]
        coding_hits = sum(1 for s in res_skills if any(ci in s for ci in CODING_INDICATORS))
        return coding_hits >= 2

    if skills:
        joined = " ".join(s.lower() for s in skills)
        return any(ci in joined for ci in CODING_INDICATORS)

    return True


def _ai_lang_note(ai_prefs: Optional[dict]) -> str:
    if not isinstance(ai_prefs, dict):
        return ""
    lang = str(ai_prefs.get("language") or "en").lower()
    if lang == "hi":
        return "\nLANGUAGE RULE: Write question text, options, explanations, and feedback in clear, natural Hindi (Devanagari script), keeping technical/domain terms, code, and JSON keys in English."
    if lang == "bilingual":
        return "\nLANGUAGE RULE: Write question text and explanations in a clean BILINGUAL style (clear English followed by concise Hindi in Devanagari), while keeping JSON keys and code in English."
    if lang == "hinglish":
        return "\nLANGUAGE RULE: Write explanations and feedback in friendly, clear Hinglish (Roman script), keeping JSON keys in English."
    return ""


# ── Pydantic Validation Models ───────────────────────────────────────

class QuestionItem(BaseModel):
    id: str = ""
    question_text: str
    question_type: str
    difficulty: str = "Intermediate"
    topic: str = "General"
    options: List[str] = Field(default_factory=list)
    correct_answer: Any = ""
    explanation: str = ""
    marks: int = 5
    evaluation_criteria: str = ""
    code_snippet: str = ""
    starter_code: str = ""
    language: str = ""
    sample_cases: List[Dict[str, str]] = Field(default_factory=list)


# ── Server-Side Temp File Store ──────────────────────────────────────

_STORE_DIR = os.path.join(tempfile.gettempdir(), "resumex_assessment_store")


def _safe_sid(sid: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]", "", str(sid or "anon"))[:32] or "anon"


def persist_server_assessment_state(sid: str, data: dict) -> None:
    try:
        os.makedirs(_STORE_DIR, exist_ok=True)
        path = os.path.join(_STORE_DIR, f"{_safe_sid(sid)}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
    except Exception:
        pass


def load_server_assessment_state(sid: str) -> Optional[dict]:
    try:
        path = os.path.join(_STORE_DIR, f"{_safe_sid(sid)}.json")
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    return None


# ── Helpers ──────────────────────────────────────────────────────────

def proficiency_level_from_score(score: float) -> str:
    if score >= 90:
        return "Expert"
    if score >= 75:
        return "Advanced"
    if score >= 60:
        return "Intermediate"
    if score >= 40:
        return "Basic"
    return "Beginner"


def topic_status_from_pct(pct: float) -> str:
    if pct >= 80:
        return "Strong"
    if pct >= 65:
        return "Good"
    if pct >= 45:
        return "Needs Improvement"
    return "Weak"


def _normalize_str(val: Any) -> str:
    return re.sub(r"\s+", " ", str(val or "").strip().lower())


def _resolve_option_answer(options: List[str], raw_answer: Any) -> Optional[str]:
    if not options:
        return None
    ans_str = str(raw_answer or "").strip()
    if not ans_str:
        return options[0]

    for opt in options:
        if opt.strip() == ans_str:
            return opt

    low = ans_str.lower()
    for opt in options:
        if opt.strip().lower() == low:
            return opt

    m = re.match(r"^(?:option\s*)?([a-d])(?:\)|\.|:|\s|$)", low)
    if m:
        idx = ord(m.group(1)) - ord("a")
        if 0 <= idx < len(options):
            return options[idx]

    if ans_str.isdigit():
        idx = int(ans_str)
        if 0 <= idx < len(options):
            return options[idx]
        if 1 <= idx <= len(options):
            return options[idx - 1]

    for opt in options:
        if low in opt.lower() or opt.lower() in low:
            return opt

    return None


def _validate_and_clean_questions(
    raw_questions: list,
    requested_count: int,
    default_difficulty: str,
    allowed_types: List[str],
    coding_domain: bool = True,
) -> List[dict]:
    seen_texts = set()
    cleaned: List[dict] = []

    for item in raw_questions:
        if not isinstance(item, dict):
            continue
        q_text = str(item.get("question_text") or item.get("question") or "").strip()
        if len(q_text) < 10:
            continue
        dedup_key = re.sub(r"[^a-z0-9\u0900-\u097F]", "", q_text.lower())[:90]
        if dedup_key and dedup_key in seen_texts:
            continue

        q_type = str(item.get("question_type") or item.get("type") or "mcq").strip().lower()
        if not coding_domain and q_type in CODE_TYPES:
            q_type = "case_study" if q_type in ("coding", "sql", "debugging") else "mcq"
        if q_type not in QUESTION_TYPE_LABELS:
            q_type = allowed_types[0] if allowed_types else "mcq"

        options = [str(o).strip() for o in (item.get("options") or []) if str(o).strip()]
        unique_opts = []
        for o in options:
            if o not in unique_opts:
                unique_opts.append(o)
        options = unique_opts

        raw_ans = item.get("correct_answer")

        if q_type == "true_false":
            options = ["True", "False"]
            low_ans = _normalize_str(raw_ans)
            correct_answer = "True" if low_ans in ("true", "t", "yes", "1", "सही", "सत्य") else "False"
            marks = 4
        elif q_type in ("mcq", "output_prediction"):
            if len(options) < 2:
                q_type = "short_answer"
                options = []
                correct_answer = str(raw_ans or "").strip()
                marks = 8
            else:
                options = options[:4]
                resolved = _resolve_option_answer(options, raw_ans)
                if not resolved:
                    continue
                correct_answer = resolved
                marks = 5
        elif q_type == "multi_select":
            if len(options) < 3:
                continue
            options = options[:5]
            if isinstance(raw_ans, list):
                ans_list = raw_ans
            elif isinstance(raw_ans, str):
                ans_list = [x.strip() for x in raw_ans.split(",") if x.strip()]
            else:
                ans_list = []
            resolved_list = []
            for a in ans_list:
                r = _resolve_option_answer(options, a)
                if r and r not in resolved_list:
                    resolved_list.append(r)
            if not resolved_list:
                resolved_list = [options[0]]
            correct_answer = resolved_list
            marks = 6
        else:
            options = []
            correct_answer = str(raw_ans or item.get("sample_solution") or "").strip()
            marks = 10 if q_type in ("coding", "sql", "debugging", "case_study", "resume_project") else 8

        try:
            item_marks = int(item.get("marks") or marks)
            marks = max(2, min(20, item_marks))
        except (TypeError, ValueError):
            pass

        sample_cases = []
        if coding_domain:
            for sc in (item.get("sample_cases") or []):
                if isinstance(sc, dict):
                    sample_cases.append({
                        "input": str(sc.get("input", "")),
                        "output": str(sc.get("output", "")),
                    })

        validated = QuestionItem(
            id=f"q{len(cleaned) + 1}",
            question_text=q_text,
            question_type=q_type,
            difficulty=str(item.get("difficulty") or default_difficulty).strip() or default_difficulty,
            topic=str(item.get("topic") or "General").strip() or "General",
            options=options,
            correct_answer=correct_answer,
            explanation=str(item.get("explanation") or "").strip() or "Review the core concept and key domain principles.",
            marks=marks,
            evaluation_criteria=str(item.get("evaluation_criteria") or "Accuracy, clarity, practical reasoning, and completeness.").strip(),
            code_snippet=str(item.get("code_snippet") or "").strip() if coding_domain else "",
            starter_code=str(item.get("starter_code") or "").strip() if coding_domain else "",
            language=str(item.get("language") or ("sql" if q_type == "sql" else "")).strip() if coding_domain else "",
            sample_cases=sample_cases[:3],
        )
        if dedup_key:
            seen_texts.add(dedup_key)
        cleaned.append(validated.model_dump())
        if len(cleaned) >= requested_count:
            break

    return cleaned


def generate_assessment_questions(llm_json_fn, config: dict, resume: Optional[dict]) -> List[dict]:
    mode = config["mode"]
    round_num = int(config.get("round", 1))
    round_meta = ROUND_CONFIG.get(round_num, ROUND_CONFIG[1])
    num_questions = int(config.get("num_questions", 8))
    difficulty = config.get("difficulty") or round_meta["difficulty"]
    skills = config.get("skills") or []
    target_role = config.get("target_role") or ""
    format_pref = config.get("format_pref") or "balanced"
    ai_prefs = config.get("ai_prefs") or {}

    coding_domain = is_coding_domain(mode, skills, target_role, resume)

    if format_pref == "objective":
        allowed_types = ["mcq", "multi_select", "true_false", "output_prediction"] if coding_domain else ["mcq", "multi_select", "true_false"]
    elif format_pref == "practical":
        allowed_types = ["coding", "sql", "debugging", "scenario", "resume_project"] if coding_domain else ["case_study", "scenario", "resume_project", "short_answer"]
    elif format_pref == "subjective":
        allowed_types = ["short_answer", "scenario", "conceptual", "resume_project"] if coding_domain else ["short_answer", "scenario", "case_study", "conceptual", "resume_project"]
    else:
        allowed_types = list(round_meta["allowed_types"] if coding_domain else round_meta["non_coding_types"])

    detected_field = (resume or {}).get("detected_field") or "Professional"
    detected_role = (resume or {}).get("detected_role") or target_role or "Professional"

    if mode == "resume":
        focus_desc = (
            f"Assess the candidate strictly on the real skills, domain expertise ({detected_field}), "
            f"work/teaching/clinical/business experience, education, and projects/initiatives listed in their resume."
        )
        if "resume_project" not in allowed_types and round_num >= 2:
            allowed_types = allowed_types + ["resume_project"]
    elif mode == "skill":
        focus_desc = f"Assess these specific skills/subjects evenly: {', '.join(skills)}."
    elif mode == "role":
        focus_desc = f"Assess real-world domain and practical readiness for the target role: {target_role}."
    else:
        focus_desc = f"Custom assessment on topics: {', '.join(skills) if skills else target_role or detected_role}."

    resume_context = json.dumps({
        "detected_field": (resume or {}).get("detected_field", ""),
        "detected_role": (resume or {}).get("detected_role", ""),
        "skills": (resume or {}).get("skills", [])[:22],
        "education": (resume or {}).get("education", [])[:4],
        "experience": (resume or {}).get("experience", [])[:4],
        "projects": (resume or {}).get("projects", [])[:5],
        "certifications": (resume or {}).get("certifications", [])[:5],
    }, indent=2) if resume else "No resume provided."

    types_str = ", ".join(allowed_types)
    domain_rule = (
        "6. For 'output_prediction' and 'debugging': include code in 'code_snippet'. For 'coding' and 'sql': include 'language', 'starter_code', and 1-2 'sample_cases'."
        if coding_domain else
        "6. IMPORTANT: This is a NON-CODING professional domain (e.g. Teaching/Education, Finance, Healthcare, Marketing, Design, Operations, etc.). Do NOT generate programming code, SQL, or software debugging questions! Use realistic domain scenarios, case studies, classroom/workplace situations, and subject-matter questions."
    )

    system = f"""You are a senior multi-industry subject-matter assessor designing a rigorous {difficulty}-level assessment.
Assessment Mode: {mode}
Round: {round_meta['name']}
Focus: {focus_desc}
Allowed question_type values (use a balanced mix of ONLY these): {types_str}
Number of questions required: {num_questions}
{_ai_lang_note(ai_prefs)}

Return ONLY a valid JSON object with this exact shape:
{{
  "questions": [
    {{
      "question_text": "Clear, unambiguous domain question",
      "question_type": "{allowed_types[0]}",
      "difficulty": "{difficulty}",
      "topic": "Specific skill or subject area (2-4 words)",
      "options": ["Option A", "Option B", "Option C", "Option D"],
      "correct_answer": "Option A",
      "explanation": "Concise 1-2 sentence explanation of why this is correct.",
      "marks": 5,
      "evaluation_criteria": "What a complete answer must cover (especially for non-MCQ).",
      "code_snippet": "",
      "starter_code": "",
      "language": "",
      "sample_cases": []
    }}
  ]
}}

STRICT QUALITY & ACCURACY RULES:
1. Generate EXACTLY {num_questions} distinct, non-duplicate, domain-accurate questions.
2. For "mcq" and "output_prediction": provide exactly 4 distinct options and set "correct_answer" to the EXACT string of the single right option.
3. For "multi_select": provide 4-5 options and set "correct_answer" to a JSON array of the exact right option strings (at least 2).
4. For "true_false": set "options" to ["True", "False"] and "correct_answer" to "True" or "False".
5. For "coding", "sql", "debugging", "short_answer", "scenario", "conceptual", "case_study", "resume_project": set "options" to [], provide a clear "correct_answer" (model solution) and strict "evaluation_criteria".
{domain_rule}
7. Do NOT include trailing commas or markdown outside JSON."""

    user = f"Candidate Context:\n{resume_context}\n\nSelected Skills: {', '.join(skills) if skills else 'N/A'}\nTarget Role: {target_role or detected_role}"

    max_tok = min(4000, max(1600, num_questions * 320))
    raw = llm_json_fn(system, user, max_tokens=max_tok)
    raw_list = raw.get("questions", []) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])

    questions = _validate_and_clean_questions(raw_list, num_questions, difficulty, allowed_types, coding_domain=coding_domain)
    if not questions:
        raise ValueError("AI could not generate valid assessment questions. Please try again.")
    return questions


def sanitize_assessment_for_client(assessment: dict) -> dict:
    """NEVER expose answer keys, explanations, or hidden evaluation rubrics before submission."""
    safe_questions = []
    for q in assessment.get("questions", []):
        safe_questions.append({
            "id": q["id"],
            "question_text": q["question_text"],
            "question_type": q["question_type"],
            "question_type_label": QUESTION_TYPE_LABELS.get(q["question_type"], q["question_type"]),
            "difficulty": q["difficulty"],
            "topic": q["topic"],
            "options": q.get("options", []),
            "marks": q.get("marks", 5),
            "code_snippet": q.get("code_snippet", ""),
            "starter_code": q.get("starter_code", ""),
            "language": q.get("language", ""),
            "sample_cases": q.get("sample_cases", []),
        })

    return {
        "assessment_id": assessment["assessment_id"],
        "title": assessment["title"],
        "mode": assessment["mode"],
        "round": assessment["round"],
        "difficulty": assessment["difficulty"],
        "skills": assessment.get("skills", []),
        "target_role": assessment.get("target_role", ""),
        "time_limit_seconds": assessment["time_limit_seconds"],
        "started_at": assessment["started_at"],
        "expires_at": assessment["expires_at"],
        "total_marks": assessment["total_marks"],
        "question_count": len(safe_questions),
        "submitted": assessment.get("submitted", False),
        "questions": safe_questions,
    }


def _evaluate_subjective_batch(llm_json_fn, items: List[dict], ai_prefs: Optional[dict] = None) -> Dict[str, dict]:
    if not items:
        return {}

    payload = []
    for it in items:
        payload.append({
            "id": it["id"],
            "question_type": it["question_type"],
            "topic": it["topic"],
            "question_text": it["question_text"],
            "code_snippet": it.get("code_snippet", ""),
            "max_marks": it["marks"],
            "reference_solution": it["correct_answer"],
            "evaluation_criteria": it["evaluation_criteria"],
            "candidate_answer": it["user_answer"],
            "selected_language": it.get("user_language", ""),
        })

    system = f"""You are a strict, fair domain evaluator grading candidate answers against a defined rubric.
For coding/SQL/debugging tasks (if any), evaluate logic, edge cases, syntax, and correctness WITHOUT claiming you executed the code.
For non-coding domain answers (teaching, commerce, healthcare, management, design, etc.), evaluate practical depth, clarity, domain accuracy, and completeness.
Do NOT award full marks for vague, off-topic, or superficial answers.
{_ai_lang_note(ai_prefs)}

Return ONLY valid JSON:
{{
  "evaluations": [
    {{
      "id": "q1",
      "marks_awarded": 6,
      "is_correct": true,
      "rubric_scores": {{
        "correctness": "Good",
        "conceptual_understanding": "Strong",
        "relevance": "High",
        "completeness": "Partial"
      }},
      "feedback": "1-2 sentence specific feedback referencing what was right or missing.",
      "improvement_suggestion": "1 concise actionable suggestion to improve the answer."
    }}
  ]
}}"""
    user = f"Grade these candidate submissions:\n{json.dumps(payload, indent=2)}"
    try:
        res = llm_json_fn(system, user, max_tokens=min(3200, 600 + len(items) * 280))
        evals = res.get("evaluations", []) if isinstance(res, dict) else []
        out = {}
        for ev in evals:
            if isinstance(ev, dict) and ev.get("id"):
                out[str(ev["id"])] = ev
        return out
    except Exception:
        return {}


def evaluate_submission(
    llm_json_fn,
    assessment: dict,
    raw_answers: dict,
    now_ts: Optional[float] = None,
    ai_prefs: Optional[dict] = None,
) -> dict:
    now_ts = now_ts or time.time()
    started_at = float(assessment.get("started_at", now_ts))
    time_limit = int(assessment.get("time_limit_seconds", 600))
    time_taken = int(max(1, min(time_limit, round(now_ts - started_at))))
    timed_out = now_ts > float(assessment.get("expires_at", now_ts + 30)) + 15
    prefs = ai_prefs or assessment.get("ai_prefs") or {}

    questions = assessment.get("questions", [])
    answers = raw_answers if isinstance(raw_answers, dict) else {}

    subjective_queue = []
    prelim_results = {}

    for q in questions:
        qid = q["id"]
        qtype = q["question_type"]
        max_marks = int(q.get("marks", 5))
        ans_entry = answers.get(qid)

        if isinstance(ans_entry, dict) and "answer" in ans_entry:
            user_ans = ans_entry.get("answer")
            user_lang = str(ans_entry.get("language") or "")
        else:
            user_ans = ans_entry
            user_lang = ""

        is_empty = (
            user_ans is None
            or (isinstance(user_ans, str) and not user_ans.strip())
            or (isinstance(user_ans, list) and len(user_ans) == 0)
        )

        if is_empty:
            prelim_results[qid] = {
                "id": qid,
                "status": "unanswered",
                "is_correct": False,
                "marks_obtained": 0.0,
                "max_marks": max_marks,
                "user_answer": "" if user_ans is None else user_ans,
                "feedback": "Question was left unanswered.",
                "improvement_suggestion": "Attempt every question; structured reasoning can earn partial marks on subjective prompts.",
            }
            continue

        if qtype in ("mcq", "true_false", "output_prediction"):
            correct = _normalize_str(user_ans) == _normalize_str(q["correct_answer"])
            prelim_results[qid] = {
                "id": qid,
                "status": "correct" if correct else "incorrect",
                "is_correct": correct,
                "marks_obtained": float(max_marks if correct else 0),
                "max_marks": max_marks,
                "user_answer": user_ans,
                "feedback": "Exact match." if correct else f"Selected '{user_ans}', whereas the correct answer is '{q['correct_answer']}'.",
                "improvement_suggestion": "" if correct else q.get("explanation", ""),
            }
        elif qtype == "multi_select":
            user_set = {_normalize_str(x) for x in (user_ans if isinstance(user_ans, list) else [user_ans]) if str(x).strip()}
            corr_list = q["correct_answer"] if isinstance(q["correct_answer"], list) else [q["correct_answer"]]
            corr_set = {_normalize_str(x) for x in corr_list if str(x).strip()}
            if user_set == corr_set and corr_set:
                earned = float(max_marks)
                status = "correct"
                is_corr = True
                fb = "All correct options selected."
            else:
                hits = len(user_set & corr_set)
                wrong = len(user_set - corr_set)
                ratio = max(0.0, (hits - wrong) / max(1, len(corr_set)))
                earned = round(max_marks * ratio, 1)
                status = "partial" if earned > 0 else "incorrect"
                is_corr = False
                fb = f"Matched {hits}/{len(corr_set)} correct option(s) with {wrong} incorrect selection(s)."
            prelim_results[qid] = {
                "id": qid,
                "status": status,
                "is_correct": is_corr,
                "marks_obtained": earned,
                "max_marks": max_marks,
                "user_answer": list(user_ans) if isinstance(user_ans, list) else [user_ans],
                "feedback": fb,
                "improvement_suggestion": "" if is_corr else q.get("explanation", ""),
            }
        else:
            subjective_queue.append({
                **q,
                "user_answer": str(user_ans).strip(),
                "user_language": user_lang,
            })

    ai_evals = _evaluate_subjective_batch(llm_json_fn, subjective_queue, ai_prefs=prefs)
    for item in subjective_queue:
        qid = item["id"]
        max_marks = int(item.get("marks", 8))
        ev = ai_evals.get(qid)
        if ev:
            try:
                awarded = float(ev.get("marks_awarded", 0))
            except (TypeError, ValueError):
                awarded = 0.0
            awarded = round(max(0.0, min(float(max_marks), awarded)), 1)
            is_corr = awarded >= (0.65 * max_marks)
            status = "correct" if awarded >= (0.8 * max_marks) else ("partial" if awarded > 0 else "incorrect")
            prelim_results[qid] = {
                "id": qid,
                "status": status,
                "is_correct": is_corr,
                "marks_obtained": awarded,
                "max_marks": max_marks,
                "user_answer": item["user_answer"],
                "rubric_scores": ev.get("rubric_scores", {}),
                "feedback": str(ev.get("feedback") or "Evaluated against domain rubric."),
                "improvement_suggestion": str(ev.get("improvement_suggestion") or ""),
            }
        else:
            word_count = len(item["user_answer"].split())
            prelim_results[qid] = {
                "id": qid,
                "status": "partial" if word_count >= 12 else "incorrect",
                "is_correct": False,
                "marks_obtained": round(max_marks * (0.4 if word_count >= 12 else 0.1), 1),
                "max_marks": max_marks,
                "user_answer": item["user_answer"],
                "feedback": "AI rubric evaluator was temporarily unavailable; provisional check applied.",
                "improvement_suggestion": "Compare your response carefully with the reference solution below.",
            }

    total_marks = 0.0
    marks_obtained = 0.0
    correct_count = 0
    incorrect_count = 0
    unanswered_count = 0

    topic_map: Dict[str, dict] = {}
    diff_map: Dict[str, dict] = {}
    question_review = []

    for q in questions:
        qid = q["id"]
        r = prelim_results[qid]
        max_m = float(r["max_marks"])
        got_m = float(r["marks_obtained"])
        total_marks += max_m
        marks_obtained += got_m

        if r["status"] == "unanswered":
            unanswered_count += 1
        elif r["is_correct"]:
            correct_count += 1
        else:
            incorrect_count += 1

        topic = q.get("topic") or "General"
        t_entry = topic_map.setdefault(topic, {"topic": topic, "obtained": 0.0, "total": 0.0, "count": 0})
        t_entry["obtained"] += got_m
        t_entry["total"] += max_m
        t_entry["count"] += 1

        diff = q.get("difficulty") or "Intermediate"
        d_entry = diff_map.setdefault(diff, {"difficulty": diff, "obtained": 0.0, "total": 0.0, "count": 0})
        d_entry["obtained"] += got_m
        d_entry["total"] += max_m
        d_entry["count"] += 1

        question_review.append({
            "id": qid,
            "question_text": q["question_text"],
            "question_type": q["question_type"],
            "question_type_label": QUESTION_TYPE_LABELS.get(q["question_type"], q["question_type"]),
            "difficulty": diff,
            "topic": topic,
            "options": q.get("options", []),
            "code_snippet": q.get("code_snippet", ""),
            "language": q.get("language", ""),
            "user_answer": r["user_answer"],
            "correct_answer": q["correct_answer"],
            "explanation": q.get("explanation", ""),
            "marks_obtained": got_m,
            "max_marks": int(max_m),
            "status": r["status"],
            "is_correct": r["is_correct"],
            "feedback": r.get("feedback", ""),
            "improvement_suggestion": r.get("improvement_suggestion", ""),
            "rubric_scores": r.get("rubric_scores", {}),
        })

    percentage = round((marks_obtained / total_marks) * 100) if total_marks > 0 else 0
    attempted = len(questions) - unanswered_count
    accuracy = round((correct_count / attempted) * 100) if attempted > 0 else 0

    topic_analysis = []
    for t in topic_map.values():
        pct = round((t["obtained"] / t["total"]) * 100) if t["total"] > 0 else 0
        topic_analysis.append({
            "topic": t["topic"],
            "score": pct,
            "marks_obtained": round(t["obtained"], 1),
            "total_marks": round(t["total"], 1),
            "question_count": t["count"],
            "status": topic_status_from_pct(pct),
        })
    topic_analysis.sort(key=lambda x: x["score"], reverse=True)

    difficulty_analysis = []
    for d in diff_map.values():
        pct = round((d["obtained"] / d["total"]) * 100) if d["total"] > 0 else 0
        difficulty_analysis.append({
            "difficulty": d["difficulty"],
            "score": pct,
            "question_count": d["count"],
        })

    feedback_and_roadmap = _generate_post_test_feedback(
        llm_json_fn,
        assessment=assessment,
        percentage=percentage,
        topic_analysis=topic_analysis,
        question_review=question_review,
        ai_prefs=prefs,
    )

    return {
        "assessment_id": assessment["assessment_id"],
        "title": assessment["title"],
        "mode": assessment["mode"],
        "round": assessment["round"],
        "difficulty": assessment["difficulty"],
        "target_role": assessment.get("target_role", ""),
        "skills": assessment.get("skills", []),
        "submitted_at": int(now_ts),
        "timed_out": timed_out,
        "total_marks": round(total_marks, 1),
        "marks_obtained": round(marks_obtained, 1),
        "percentage": percentage,
        "performance_level": proficiency_level_from_score(percentage),
        "total_questions": len(questions),
        "correct_answers": correct_count,
        "incorrect_answers": incorrect_count,
        "unanswered_questions": unanswered_count,
        "accuracy": accuracy,
        "time_taken_seconds": time_taken,
        "topic_analysis": topic_analysis,
        "difficulty_analysis": difficulty_analysis,
        "question_review": question_review,
        "ai_feedback": feedback_and_roadmap.get("ai_feedback", {}),
        "learning_roadmap": feedback_and_roadmap.get("learning_roadmap", []),
    }


def _generate_post_test_feedback(
    llm_json_fn,
    assessment: dict,
    percentage: int,
    topic_analysis: list,
    question_review: list,
    ai_prefs: Optional[dict] = None,
) -> dict:
    weak_topics = [t for t in topic_analysis if t["score"] < 65]
    strong_topics = [t for t in topic_analysis if t["score"] >= 75]
    missed = [
        {"topic": q["topic"], "question": q["question_text"][:140], "status": q["status"]}
        for q in question_review if not q["is_correct"]
    ][:6]

    system = f"""You are an expert multi-domain career mentor. Based on a candidate's assessment results,
generate concise personalized feedback and a step-by-step learning roadmap for weak areas appropriate to their field.
Do NOT invent or include external website URLs.
{_ai_lang_note(ai_prefs)}

Return ONLY valid JSON:
{{
  "ai_feedback": {{
    "strong_areas": ["..."],
    "weak_areas": ["..."],
    "misunderstood_concepts": ["..."],
    "recommended_topics": ["..."],
    "suggested_practice": ["..."],
    "next_assessment_recommendation": "Short specific recommendation on what round/topic to take next."
  }},
  "learning_roadmap": [
    {{
      "topic": "Topic name",
      "current_proficiency": "Weak / 40%",
      "importance_for_role": "High / Medium",
      "what_to_learn": ["Subtopic 1", "Subtopic 2"],
      "learning_sequence": "Step 1 -> Step 2 -> Step 3",
      "practice_suggestion": "Specific practical exercise to build mastery",
      "recommended_next_test": "Skill-based Intermediate test on ..."
    }}
  ]
}}"""
    user = json.dumps({
        "title": assessment["title"],
        "round": assessment["round"],
        "target_role": assessment.get("target_role") or "Professional Role",
        "overall_score": percentage,
        "strong_topics": strong_topics,
        "weak_topics": weak_topics,
        "missed_questions": missed,
    }, indent=2)

    try:
        data = llm_json_fn(system, user, max_tokens=1100)
        if isinstance(data, dict):
            return data
    except Exception:
        pass

    return {
        "ai_feedback": {
            "strong_areas": [t["topic"] for t in strong_topics] or ["Completed assessment attempt"],
            "weak_areas": [t["topic"] for t in weak_topics] or ["None major detected"],
            "misunderstood_concepts": [m["topic"] for m in missed[:3]],
            "recommended_topics": [t["topic"] for t in weak_topics[:3]],
            "suggested_practice": ["Review explanations for missed questions and practice targeted exercises per weak topic."],
            "next_assessment_recommendation": (
                f"Try Round {min(4, assessment['round'] + 1)} next."
                if percentage >= 60 else
                f"Retry Round {assessment['round']} after revising the weak topics."
            ),
        },
        "learning_roadmap": [
            {
                "topic": t["topic"],
                "current_proficiency": f"{t['status']} ({t['score']}%)",
                "importance_for_role": "High",
                "what_to_learn": [f"Core fundamentals and practical scenarios in {t['topic']}"],
                "learning_sequence": f"Concepts -> Applied examples -> Practice cases in {t['topic']}",
                "practice_suggestion": f"Complete 5 targeted exercises focusing on {t['topic']}.",
                "recommended_next_test": f"Skill Assessment: {t['topic']}",
            }
            for t in weak_topics[:4]
        ],
    }


def update_proficiencies(existing: dict, result: dict) -> dict:
    profs = dict(existing or {})
    round_num = int(result.get("round", 1))
    diff_weight = ROUND_CONFIG.get(round_num, ROUND_CONFIG[1])["difficulty_weight"]

    for t in result.get("topic_analysis", []):
        topic = t["topic"]
        raw_score = float(t["score"])
        q_count = int(t.get("question_count", 1))
        coverage_factor = min(1.0, 0.72 + (q_count * 0.08))
        adjusted = min(100.0, raw_score * diff_weight * coverage_factor)

        prev = profs.get(topic)
        if prev:
            attempts = int(prev.get("attempts", 1)) + 1
            total_q = int(prev.get("questions_answered", 1)) + q_count
            blended = round((float(prev.get("score", 0)) * 0.45) + (adjusted * 0.55))
        else:
            attempts = 1
            total_q = q_count
            blended = round(min(78.0, adjusted) if q_count < 2 else adjusted)

        blended = max(0, min(100, int(blended)))
        profs[topic] = {
            "topic": topic,
            "score": blended,
            "level": proficiency_level_from_score(blended),
            "attempts": attempts,
            "questions_answered": total_q,
            "last_score": int(raw_score),
            "updated_at": result.get("submitted_at", int(time.time())),
        }

    return profs


def compute_dashboard_summary(history: list, proficiencies: dict, resume: Optional[dict], readiness: Optional[dict]) -> dict:
    total_tests = len(history)
    if total_tests == 0:
        return {
            "total_tests": 0,
            "overall_score": 0,
            "knowledge_level": "Not Assessed",
            "average_accuracy": 0,
            "job_readiness_score": readiness.get("job_readiness_score") if readiness else None,
            "strongest_skills": [],
            "weakest_skills": [],
            "recommended_next": "Start with Round 1 Resume-Based or Skill Assessment to establish your baseline.",
            "unlocked_rounds": [1],
        }

    avg_score = round(sum(h.get("percentage", 0) for h in history) / total_tests)
    avg_acc = round(sum(h.get("accuracy", 0) for h in history) / total_tests)

    prof_list = sorted(proficiencies.values(), key=lambda x: x["score"], reverse=True)
    strongest = [p for p in prof_list if p["score"] >= 65][:4]
    weakest = sorted([p for p in prof_list if p["score"] < 65], key=lambda x: x["score"])[:4]

    unlocked = {1}
    for h in history:
        r = int(h.get("round", 1))
        if h.get("percentage", 0) >= 60 and r < 4:
            unlocked.add(r + 1)

    highest_unlocked = max(unlocked)
    if weakest:
        rec = f"Practice '{weakest[0]['topic']}' (currently {weakest[0]['score']}%) or try Round {highest_unlocked}."
    else:
        rec = f"You unlocked Round {highest_unlocked}! Challenge yourself with a Round {highest_unlocked} assessment."

    return {
        "total_tests": total_tests,
        "overall_score": avg_score,
        "knowledge_level": proficiency_level_from_score(avg_score),
        "average_accuracy": avg_acc,
        "job_readiness_score": readiness.get("job_readiness_score") if readiness else None,
        "strongest_skills": strongest,
        "weakest_skills": weakest,
        "recommended_next": rec,
        "unlocked_rounds": sorted(unlocked),
    }


def compute_job_readiness(
    llm_json_fn,
    resume: Optional[dict],
    proficiencies: dict,
    history: list,
    target_role: str,
    ai_prefs: Optional[dict] = None,
) -> dict:
    resume_skills = (resume or {}).get("skills", [])
    assessed = list(proficiencies.values())

    system = f"""You are a senior multi-industry hiring advisor evaluating a candidate's indicative job readiness for "{target_role}" (which can be in ANY field — Teaching, Software, Finance, Healthcare, Marketing, Design, Core Engineering, etc.).
Compare the skills/qualifications claimed on their resume with their actual assessed test scores for the target role.
Highlight discrepancies (e.g. skill listed on resume but low test score).
Include a clear disclaimer that this is an indicative assessment, not a hiring guarantee.
{_ai_lang_note(ai_prefs)}

Return ONLY valid JSON:
{{
  "target_role": "{target_role}",
  "job_readiness_score": 74,
  "readiness_label": "Moderately Ready",
  "disclaimer": "Indicative readiness estimate based on your self-assessments and resume profile — not a guaranteed hiring prediction.",
  "verified_strengths": ["..."],
  "skill_gaps_and_risks": ["..."],
  "resume_vs_assessment_gaps": ["..."],
  "priority_roadmap": [
    {{"step": 1, "focus": "...", "action": "..."}}
  ],
  "summary": "2-3 sentence honest executive summary."
}}"""
    user = json.dumps({
        "target_role": target_role,
        "detected_field": (resume or {}).get("detected_field", ""),
        "resume_skills": resume_skills,
        "education": (resume or {}).get("education", []),
        "total_experience_years": (resume or {}).get("total_experience_years", 0),
        "assessed_skill_proficiencies": assessed,
        "recent_test_scores": [
            {"title": h.get("title"), "round": h.get("round"), "score": h.get("percentage")}
            for h in history[-6:]
        ],
    }, indent=2)

    data = llm_json_fn(system, user, max_tokens=950)
    if isinstance(data, dict):
        try:
            score = max(0, min(100, int(round(float(data.get("job_readiness_score", 0))))))
        except (TypeError, ValueError):
            score = 0
        data["job_readiness_score"] = score
        data["target_role"] = target_role
        data.setdefault("disclaimer", "Indicative readiness estimate based on your self-assessments and resume alignment — not a guaranteed hiring prediction.")
        return data
    raise ValueError("Could not compute job readiness analysis.")


def generate_mock_interview_session(
    llm_json_fn,
    resume: Optional[dict],
    target_role: str,
    ai_prefs: Optional[dict] = None,
) -> dict:
    resume_ctx = json.dumps({
        "detected_field": (resume or {}).get("detected_field", ""),
        "skills": (resume or {}).get("skills", [])[:15],
        "education": (resume or {}).get("education", [])[:3],
        "experience": (resume or {}).get("experience", [])[:3],
        "projects": (resume or {}).get("projects", [])[:4],
    }, indent=2) if resume else "No resume uploaded."

    system = f"""You are an experienced interviewer conducting a written mock interview for "{target_role}" (adapt naturally to the profession — whether Teaching/Education, Software/IT, Finance, Healthcare, Marketing, Design, or Core Engineering).
Generate 5 focused interview questions covering:
1. Core Domain / Subject Knowledge
2. Resume-based Experience / Background
3. Practical Work / Projects / Initiatives Deep-dive
4. Situational / Problem-Solving Scenario
5. HR / Behavioral
{_ai_lang_note(ai_prefs)}

Return ONLY valid JSON:
{{
  "role": "{target_role}",
  "questions": [
    {{
      "id": "m1",
      "category": "Domain Core / Resume / Practical / Scenario / HR",
      "question": "Clear interview question",
      "what_interviewer_looks_for": "Key points expected in a strong response"
    }}
  ]
}}"""
    user = f"Candidate profile:\n{resume_ctx}"
    data = llm_json_fn(system, user, max_tokens=1050)
    qs = data.get("questions", []) if isinstance(data, dict) else []
    cleaned = []
    for i, q in enumerate(qs[:5]):
        if isinstance(q, dict) and q.get("question"):
            cleaned.append({
                "id": f"m{i + 1}",
                "category": str(q.get("category") or "Domain Core"),
                "question": str(q["question"]).strip(),
                "what_interviewer_looks_for": str(q.get("what_interviewer_looks_for") or ""),
            })
    if not cleaned:
        raise ValueError("Could not generate mock interview questions.")
    return {
        "session_id": str(uuid.uuid4())[:10],
        "role": target_role,
        "mode": "Written Interactive Q&A",
        "questions": cleaned,
    }


def evaluate_mock_interview_answer(
    llm_json_fn,
    question: str,
    category: str,
    expected: str,
    answer: str,
    role: str,
    ai_prefs: Optional[dict] = None,
) -> dict:
    system = f"""You are an experienced interviewer for "{role}" evaluating a candidate's written answer.
Score fairly from 0 to 10 on Correctness, Depth, and Clarity. Give actionable feedback and a strong model answer suited to their field.
{_ai_lang_note(ai_prefs)}

Return ONLY valid JSON:
{{
  "correctness_score": 8,
  "depth_score": 7,
  "clarity_score": 8,
  "overall_score": 77,
  "strengths": ["..."],
  "improvements": ["..."],
  "feedback": "2 sentence constructive critique.",
  "better_answer": "A concise, well-structured example of a stronger answer."
}}"""
    user = json.dumps({
        "role": role,
        "category": category,
        "question": question,
        "expected_focus": expected,
        "candidate_written_answer": answer,
    }, indent=2)
    data = llm_json_fn(system, user, max_tokens=750)
    if isinstance(data, dict):
        for k in ("correctness_score", "depth_score", "clarity_score"):
            try:
                data[k] = max(0, min(10, int(round(float(data.get(k, 5))))))
            except (TypeError, ValueError):
                data[k] = 5
        try:
            data["overall_score"] = max(0, min(100, int(round(float(data.get("overall_score", 60))))))
        except (TypeError, ValueError):
            data["overall_score"] = round(((data["correctness_score"] + data["depth_score"] + data["clarity_score"]) / 30) * 100)
        return data
    raise ValueError("Could not evaluate answer.")
