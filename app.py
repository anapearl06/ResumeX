import os
import json
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional
from flask import Flask, render_template, request, jsonify, session
from pydantic import BaseModel, Field
from resume_parser import read_resume, parse_resume
from groq import Groq
from dotenv import load_dotenv
from blueprints.assessment import assessment_bp, init_assessment

load_dotenv()

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(
    __name__,
    template_folder=os.path.join(ROOT_DIR, "templates"),
    static_folder=os.path.join(ROOT_DIR, "static"),
)
app.secret_key = os.environ.get("SECRET_KEY") or "resumex-session-secret-v1"
app.config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024  # 4MB max (safe under Vercel 4.5MB serverless payload limit)

RESUME_KEYWORDS = [
    # Universal English resume markers
    "experience", "education", "skills", "resume", "curriculum", "vitae", "biodata",
    "objective", "summary", "employment", "qualification", "qualifications",
    "certification", "certifications", "project", "projects", "training",
    "references", "contact", "address", "phone", "mobile", "email", "linkedin",
    "github", "portfolio", "career", "work history", "professional", "intern",
    "internship", "bachelor", "master", "degree", "diploma", "university",
    "college", "school", "board", "institute", "academy", "gpa", "cgpa",
    "percentage", "achievement", "achievements", "award", "awards", "workshop",
    "seminar", "publication", "research", "volunteer", "languages", "declaration",
    "responsibilities", "duties", "profile",
    # Non-tech domain markers (Teaching, Healthcare, Finance, Arts, Marketing, Core, Law)
    "teaching", "teacher", "faculty", "lecturer", "professor", "classroom", "pedagogy",
    "b.ed", "m.ed", "ctet", "hospital", "clinical", "nursing", "patient", "medical",
    "mbbs", "accounting", "accountant", "finance", "commerce", "b.com", "m.com",
    "mba", "bba", "ba ", "ma ", "b.sc", "m.sc", "b.tech", "m.tech", "bca", "mca",
    "marketing", "sales", "operations", "administration", "design", "advocate", "llb",
    # Hindi / Devanagari resume markers
    "शिक्षा", "अनुभव", "कौशल", "योग्यता", "बायोडाटा", "परिचय", "संपर्क", "उद्देश्य", "प्रमाणपत्र",
]


def is_likely_resume(text: str) -> bool:
    if not text or len(text.strip()) < 40:
        return False
    text_lower = text.lower()
    matches = sum(1 for kw in RESUME_KEYWORDS if kw in text_lower)
    has_email = bool(re.search(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", text))
    has_phone = bool(re.search(r"(?:\+?\d[\d\s\-()]{7,}\d)", text))
    score = matches + (1 if has_email else 0) + (1 if has_phone else 0)
    return score >= 3


MODEL = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")
FALLBACK_MODEL = "openai/gpt-oss-120b"
_groq_client = None


def get_client():
    global _groq_client
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError(
            "GROQ_API_KEY is not configured. Please add GROQ_API_KEY in your environment variables (or Vercel Project Settings -> Environment Variables)."
        )
    if _groq_client is None:
        _groq_client = Groq(api_key=api_key)
    return _groq_client


# ── In-memory storage (paired with client-side fallback for Vercel serverless) ──
_store = {}


def _sid():
    if "_id" not in session:
        import uuid
        session["_id"] = str(uuid.uuid4())[:8]
    return session["_id"]


def _get(key):
    s = _sid()
    return _store.get(s, {}).get(key)


def _set(key, val):
    s = _sid()
    if s not in _store:
        _store[s] = {}
    _store[s][key] = val


def _get_dict(key):
    val = _get(key)
    return val if val else {}


def _get_list(key):
    val = _get(key)
    return val if isinstance(val, list) else []


def infer_default_role(resume: Optional[dict]) -> str:
    if isinstance(resume, dict):
        for k in ("detected_role", "detected_field"):
            val = str(resume.get(k) or "").strip()
            if val and val.lower() != "general professional":
                return val
        exps = resume.get("experience") or []
        if exps and isinstance(exps[0], dict) and exps[0].get("role"):
            return str(exps[0]["role"]).strip()
    return "Professional"


def build_ai_style_instruction(ai_prefs: Optional[dict]) -> str:
    """Turn user Settings (language: en / hi / bilingual / hinglish, style, tone) into clear LLM prompt guidance while keeping JSON keys English."""
    if not isinstance(ai_prefs, dict):
        return ""
    lang = str(ai_prefs.get("language") or "en").lower()
    style = str(ai_prefs.get("style") or "concise").lower()
    tone = str(ai_prefs.get("tone") or "simple").lower()

    parts = []
    if lang == "hi":
        parts.append(
            "Write ALL descriptive text values, evaluations, summaries, reasons, strengths, weaknesses, tips, and suggestions in clear, natural, everyday Hindi (Devanagari script — सरल और स्वाभाविक हिन्दी). Keep JSON property keys in English, and keep proper nouns, degree names, or standard domain/tool names natural (e.g. B.Ed, CTET, React, Python, Tally, MS Excel)."
        )
    elif lang == "bilingual":
        parts.append(
            "Write descriptive text values in a clean BILINGUAL format combining English and Hindi (Devanagari) — e.g. 'Clear classroom management & lesson planning — कक्षा प्रबंधन और पाठ योजना में स्पष्ट अनुभव' or a concise English point followed by ' | हिन्दी: ...', while keeping all JSON property keys in English."
        )
    elif lang == "hinglish":
        parts.append(
            "Write descriptive text values in friendly, natural Hinglish (Roman script), while keeping JSON property keys in English."
        )
    else:
        parts.append("Write all text values in clear, natural English.")

    if style == "detailed":
        parts.append("Provide thorough, well-explained insights.")
    else:
        parts.append("Keep explanations crisp, concise, and practical.")

    if tone == "technical":
        parts.append("Use precise domain-specific professional terminology suited to the candidate's field.")
    else:
        parts.append("Use approachable, easy-to-understand wording suitable for students, freshers, and professionals across any field.")

    return "\nSTYLE & LANGUAGE PREFERENCES:\n- " + "\n- ".join(parts)


def compute_profile_strength(resume: dict) -> int:
    """Fair, domain-agnostic profile completeness indicator across ALL professions & career stages."""
    if not isinstance(resume, dict):
        return 0
    score = 0
    if resume.get("name"):
        score += 12
    if resume.get("email"):
        score += 9
    if resume.get("phone"):
        score += 9

    skills = resume.get("skills") or []
    score += min(24, len(skills) * 3)

    education = resume.get("education") or []
    summary = str(resume.get("summary") or "").strip()
    if education:
        score += min(14, len(education) * 7)
    elif summary:
        score += 8

    exp = resume.get("experience") or []
    projects = resume.get("projects") or []
    certs = resume.get("certifications") or []
    achievements = resume.get("achievements") or []

    # Experience + practical portfolio/initiatives/certifications balance fairly for both experienced professionals & freshers
    exp_pts = min(20, len(exp) * 10)
    portfolio_items = len(projects) + len(certs) + len(achievements)
    port_pts = min(18, portfolio_items * 5)

    # Freshers with strong education + projects/certifications/achievements shouldn't be unfairly penalized
    combined_exp_port = min(32, exp_pts + port_pts + (4 if summary else 0))
    score += combined_exp_port

    return max(0, min(100, score))


def enrich_resume(resume_dict: dict) -> dict:
    if not isinstance(resume_dict, dict):
        return resume_dict
    enriched = dict(resume_dict)
    enriched.setdefault("detected_field", "General Professional")
    enriched.setdefault("detected_role", "")
    enriched.setdefault("summary", "")
    enriched.setdefault("location", "")
    enriched.setdefault("education", [])
    enriched.setdefault("achievements", [])
    enriched["profile_strength"] = compute_profile_strength(enriched)
    return enriched


# ── Pydantic Model for Universal Deep Resume Analysis Report ─────────
class ResumeAnalysisReport(BaseModel):
    detected_domain: str = "General Professional"
    overview: Dict[str, Any] = Field(default_factory=dict)
    summary_evaluation: Dict[str, Any] = Field(default_factory=dict)
    skill_groups: List[Dict[str, Any]] = Field(default_factory=list)
    categorized_skills: Dict[str, List[str]] = Field(default_factory=dict)
    experience_analysis: Dict[str, Any] = Field(default_factory=dict)
    projects_analysis: Dict[str, Any] = Field(default_factory=dict)
    education_certifications: Dict[str, Any] = Field(default_factory=dict)
    ats_readability: Dict[str, Any] = Field(default_factory=dict)
    strengths: List[str] = Field(default_factory=list)
    weaknesses: List[str] = Field(default_factory=list)
    improvement_suggestions: List[str] = Field(default_factory=list)
    rewrite_suggestions: List[Dict[str, str]] = Field(default_factory=list)


def _parse_llm_raw_json(raw: str):
    raw = re.sub(r"<think>[\s\S]*?</think>", "", raw or "").strip()
    raw = re.sub(r"```(?:json)?", "", raw).strip()

    def extract_json(text):
        candidates = []
        start = None
        for i, ch in enumerate(text):
            if ch in "{[":
                start = i
                break
        if start is None:
            return None
        depth = 0
        in_str = False
        escape = False
        for j in range(start, len(text)):
            ch = text[j]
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
            if ch in "{[":
                depth += 1
            elif ch in "}]":
                depth -= 1
                if depth == 0:
                    candidates.append(text[start:j + 1])
                    break
        for cand in candidates:
            cand = re.sub(r",\s*([}\]])", r"\1", cand)
            try:
                return json.loads(cand)
            except Exception:
                continue
        return None

    parsed = extract_json(raw)
    if parsed is not None:
        return parsed

    cleaned = raw.replace("\n", " ")
    cleaned = re.sub(r",\s*([}\]])", r"\1", cleaned)
    return json.loads(cleaned)


def llm_json(system_prompt, user_content, max_tokens=None):
    client = get_client()
    last_err = None
    # Give thinking models ample token headroom so <think> blocks never truncate JSON output
    effective_max_tokens = max(4096, int(max_tokens)) if max_tokens else 4096
    for model_name in (MODEL, FALLBACK_MODEL, "openai/gpt-oss-20b"):
        try:
            sys_content = system_prompt + ("\n/no_think" if "qwen" in model_name.lower() else "")
            kwargs = {
                "model": model_name,
                "temperature": 0,
                "max_tokens": effective_max_tokens,
                "messages": [
                    {"role": "system", "content": sys_content},
                    {"role": "user", "content": user_content},
                ],
            }
            completion = client.chat.completions.create(**kwargs)
            raw = (completion.choices[0].message.content or "").strip()
            return _parse_llm_raw_json(raw)
        except Exception as e:
            last_err = e
            continue
    raise last_err


@app.errorhandler(413)
def too_large(e):
    return jsonify({"error": "File is too large. Maximum upload size is 4MB."}), 413


# ── Landing ──────────────────────────────────────────────────────────
@app.route("/")
def index():
    return render_template("index.html")


# ── Candidate Routes ─────────────────────────────────────────────────
@app.route("/candidate")
def candidate_dashboard():
    return render_template("candidate/dashboard.html", active="dashboard")


@app.route("/candidate/upload")
def candidate_upload():
    return render_template("candidate/upload.html", active="analysis")


@app.route("/candidate/analysis")
def candidate_analysis():
    return render_template("candidate/analysis.html", active="analysis")


@app.route("/candidate/jobs")
def candidate_jobs():
    return render_template("candidate/jobs.html", active="jobs")


@app.route("/candidate/skills")
def candidate_skills():
    return render_template("candidate/skills.html", active="skills")


@app.route("/candidate/interview")
def candidate_interview():
    return render_template("candidate/interview.html", active="interview")


@app.route("/candidate/jd-matcher")
def candidate_jd_matcher():
    return render_template("candidate/jd_matcher.html", active="jd")


@app.route("/candidate/progress")
def candidate_progress():
    return render_template("candidate/progress.html", active="progress")


@app.route("/candidate/settings")
def candidate_settings():
    return render_template("settings.html", portal="candidate", active="settings")


# ── HR Routes ────────────────────────────────────────────────────────
@app.route("/hr")
def hr_dashboard():
    return render_template("hr/dashboard.html", active="dashboard")


@app.route("/hr/jobs")
def hr_jobs():
    return render_template("hr/jobs.html", active="jobs")


@app.route("/hr/jobs/create")
def hr_job_create():
    return render_template("hr/job_create.html", active="jobs")


@app.route("/hr/candidates")
def hr_candidates():
    return render_template("hr/candidates.html", active="candidates")


@app.route("/hr/candidate/<int:cid>")
def hr_candidate_detail(cid):
    return render_template("hr/candidate_detail.html", cid=cid, active="candidates")


@app.route("/hr/compare")
def hr_compare():
    return render_template("hr/compare.html", active="compare")


@app.route("/hr/shortlist")
def hr_shortlist():
    return render_template("hr/shortlist.html", active="shortlist")


@app.route("/hr/analytics")
def hr_analytics():
    return render_template("hr/analytics.html", active="analytics")


@app.route("/hr/reports")
def hr_reports():
    return render_template("hr/reports.html", active="reports")


@app.route("/hr/settings")
def hr_settings():
    return render_template("settings.html", portal="hr", active="settings")


# ══════════════════════════════════════════════════════════════════════
# API ENDPOINTS
# ══════════════════════════════════════════════════════════════════════

@app.route("/api/health", methods=["GET"])
def api_health():
    return jsonify({
        "status": "ok",
        "groq_configured": bool(os.getenv("GROQ_API_KEY")),
        "model": MODEL,
        "runtime": "vercel-serverless-ready",
    })


# ── Rumi — Universal AI Career Companion ─────────────────────────────
@app.route("/api/rumi/chat", methods=["POST"])
def api_rumi_chat():
    body = request.get_json(silent=True) or {}
    message = str(body.get("message") or "").strip()
    if not message:
        return jsonify({"error": "Message cannot be empty"}), 400
    if len(message) > 2000:
        return jsonify({"error": "Message is too long (max 2000 characters)."}), 400

    portal = str(body.get("portal") or "candidate").lower()
    ai_prefs = body.get("ai_prefs") or {}
    context = body.get("context") or {}
    history = body.get("history") or []

    lang = str(ai_prefs.get("language") or "en").lower()
    style = str(ai_prefs.get("style") or "concise").lower()
    tone = str(ai_prefs.get("tone") or "simple").lower()

    if lang == "hi":
        lang_rule = "Respond in natural, clear, everyday Hindi (Devanagari script — सरल हिन्दी) unless the user explicitly asks to switch to English."
    elif lang == "bilingual":
        lang_rule = "Respond in a helpful BILINGUAL format (concise English paired with clear Hindi in Devanagari script) so both English and Hindi readers understand effortlessly."
    elif lang == "hinglish":
        lang_rule = "Respond in friendly, natural Hinglish unless the user asks for pure English or Devanagari Hindi."
    else:
        lang_rule = "Respond in warm, clear English. If the user writes in Hindi/Hinglish or asks to switch to Hindi, switch naturally to clear Hindi/Hinglish."

    role_guidance = (
        "You are assisting a RECRUITER across any industry (Education, IT/Software, Healthcare, Finance, Marketing, Design, Core Engineering, etc.). Help them understand candidate profiles, explain AI shortlist scores, compare skills/qualifications, summarize hiring data, and suggest thoughtful follow-up interview questions. Never infer protected characteristics and never advise blind automatic rejection."
        if portal == "hr" else
        "You are assisting a CANDIDATE / PROFESSIONAL / STUDENT from ANY career field (Teaching/Education, Software/Frontend/Backend/Full-Stack, Finance/Accounting, Healthcare, Marketing, Design, Core Engineering, Law, Arts, etc.). Help them understand their resume analysis, profile/ATS readability estimates, missing keywords, skill gaps, job matches, self-assessment results, and interview preparation. Give practical, realistic improvement steps tailored strictly to THEIR field."
    )

    system_prompt = f"""You are Rumi — "Your AI Career Companion" inside ResumeX.
Persona: A warm, knowledgeable senior mentor and multi-domain career advisor. Friendly, practical, honest, and encouraging (not robotic, not overly formal).

{role_guidance}

CRITICAL RULES:
- {lang_rule}
- Style: {'detailed with structured bullet points' if style == 'detailed' else 'concise, structured, and easy to scan (3-6 sentences or crisp bullets)'}.
- Tone: {'domain-precise and professional' if tone == 'technical' else 'simple, approachable, and easy to understand'}.
- NEVER invent skills, experience, degrees, projects, certifications, or candidate records that are not present in the provided context.
- Never assume the user is in IT/Software unless their resume or question is actually about IT/Software.
- Clearly distinguish extracted facts from your recommendations.
- When discussing ATS or readiness scores, treat them honestly as estimates/indicators rather than official employer decisions."""

    messages = [{"role": "system", "content": system_prompt}]
    if context:
        messages.append({
            "role": "system",
            "content": f"Current workspace context (anonymized / non-PII):\n{json.dumps(context, indent=2)[:3500]}",
        })

    for h in history[-6:]:
        if isinstance(h, dict) and h.get("role") in ("user", "assistant") and h.get("content"):
            messages.append({"role": h["role"], "content": str(h["content"])[:1000]})

    if not messages or messages[-1].get("role") != "user" or messages[-1].get("content") != message:
        messages.append({"role": "user", "content": message})

    try:
        client = get_client()
        max_tok = 2048
        last_err = None
        for model_name in (MODEL, FALLBACK_MODEL, "openai/gpt-oss-20b"):
            try:
                completion = client.chat.completions.create(
                    model=model_name,
                    temperature=0.35,
                    max_tokens=max_tok,
                    messages=messages,
                )
                raw = (completion.choices[0].message.content or "").strip()
                reply = re.sub(r"<think>[\s\S]*?</think>", "", raw).strip()
                if reply:
                    return jsonify({"reply": reply})
            except Exception as err:
                last_err = err
                continue
        raise last_err or RuntimeError("Empty AI response")
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── Instant Language Converter (English / हिन्दी / Bilingual) ────────
@app.route("/api/translate-content", methods=["POST"])
def api_translate_content():
    """Convert any existing ResumeX JSON report or parsed resume summary/details into Hindi, English, or Bilingual without re-inventing facts."""
    body = request.get_json(silent=True) or {}
    target_lang = str(body.get("target_lang") or "hi").strip().lower()
    payload = body.get("payload")
    if not payload or not isinstance(payload, (dict, list)):
        return jsonify({"error": "Valid payload is required for translation."}), 400

    if target_lang == "hi":
        lang_spec = (
            "Translate all descriptive human-readable string values into clear, natural, everyday Hindi (Devanagari script — सरल और स्वाभाविक हिन्दी). "
            "Keep person names, email addresses, phone numbers, URLs, numeric scores, and standard technical/degree/tool terms (like B.Ed, CTET, Python, React, SQL, GST, Tally, MBA) accurate and natural."
        )
    elif target_lang == "bilingual":
        lang_spec = (
            "Convert all descriptive human-readable string values into a concise BILINGUAL format: clear English followed by ' — ' and natural Hindi (Devanagari script). "
            "Keep person names, emails, phone numbers, numeric scores, and short skill tag names clean and readable."
        )
    else:
        lang_spec = "Convert all descriptive human-readable string values into clear, natural, professional English."

    system = f"""You are a precise bilingual career-report translator for ResumeX.
{lang_spec}

CRITICAL RULES:
1. Preserve the EXACT JSON structure, nesting, array lengths, boolean values, numbers, and ALL JSON object keys in English!
2. Do NOT add, remove, or rename any JSON keys.
3. Do NOT change email, phone, or numeric score values.
4. Return ONLY valid JSON."""

    user = json.dumps(payload, ensure_ascii=False, indent=2)[:14000]
    try:
        translated = llm_json(system, user, max_tokens=3200)
        return jsonify({"target_lang": target_lang, "translated": translated})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── Upload & Parse Resume (Any Field / Profession) ───────────────────
@app.route("/api/upload", methods=["POST"])
def api_upload():
    if "resume" not in request.files:
        return jsonify({"error": "No file uploaded"}), 400
    file = request.files["resume"]
    if not file.filename:
        return jsonify({"error": "No file selected"}), 400
    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    if ext not in ("pdf", "docx", "txt"):
        return jsonify({"error": "Only PDF, DOCX, and TXT files are supported"}), 400
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=f".{ext}") as tmp:
            file.save(tmp.name)
            tmp_path = tmp.name
        resume_text = read_resume(tmp_path)
        if not is_likely_resume(resume_text):
            return jsonify({
                "error": "This file doesn't appear to contain readable resume text. Please upload a valid text-based resume (PDF or DOCX)."
            }), 400
        parsed = parse_resume(resume_text)
        data = enrich_resume(parsed.model_dump())
        _set("resume", data)
        _set("resume_text", resume_text)
        _set("resume_analysis", None)
        _set("job_matches", None)
        _set("skill_gap", None)
        _set("interview_prep", None)
        _set("jd_match", None)
        return jsonify(data)
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass


# ── Get Stored Resume ───────────────────────────────────────────────
@app.route("/api/resume", methods=["GET"])
def api_get_resume():
    resume = _get("resume")
    if not resume:
        return jsonify({"error": "No resume uploaded yet"}), 404
    return jsonify(enrich_resume(resume))


# ── Universal Deep Structured Resume Analysis (Any Profession) ───────
@app.route("/api/resume-analysis", methods=["POST"])
def api_resume_analysis():
    body = request.get_json(silent=True) or {}
    resume = _get("resume") or body.get("resume")
    if not resume:
        return jsonify({"error": "No resume uploaded yet"}), 400
    resume = enrich_resume(resume)
    _set("resume", resume)

    jd = str(body.get("job_description") or "").strip()
    ai_prefs = body.get("ai_prefs") or {}
    style_note = build_ai_style_instruction(ai_prefs)

    # Strip contact PII before sending to LLM
    safe_resume = {
        "name": resume.get("name", ""),
        "detected_field": resume.get("detected_field", ""),
        "detected_role": resume.get("detected_role", ""),
        "summary": resume.get("summary", ""),
        "total_experience_years": resume.get("total_experience_years", 0),
        "skills": resume.get("skills", []),
        "education": resume.get("education", []),
        "experience": resume.get("experience", []),
        "projects": resume.get("projects", []),
        "certifications": resume.get("certifications", []),
        "achievements": resume.get("achievements", []),
    }

    system = f"""You are an expert universal career mentor and resume reviewer across ALL industries — including Teaching & Education, Software Engineering (Frontend, Backend, Full Stack, AI/Data), Finance & Commerce, Healthcare & Nursing, Marketing & Sales, Design & Media, Core Engineering, HR, Law, Public Service, and Freshers.
Analyze the candidate's extracted resume data honestly and thoroughly according to the standards of THEIR actual field (NEVER judge a non-tech resume by IT/coding criteria, and NEVER tell a Teacher, Nurse, or Accountant to learn coding unless their target JD asks for it!).
NEVER invent skills, projects, degrees, or achievements not present in the resume data.
Categorize ONLY skills that actually appear in the resume into 3–6 meaningful domain-appropriate groups inside "skill_groups".
Clearly label ATS / Resume Readability as an indicative estimate (NOT an official commercial ATS score).
{style_note}

Return ONLY valid JSON matching this exact structure:
{{
  "detected_domain": "Clear domain name (e.g. 'Education & Teaching', 'Full Stack Development', 'Finance & Accounting', 'Healthcare')",
  "overview": {{
    "headline": "Suggested crisp professional headline tailored strictly to their real field, skills, and experience",
    "experience_summary": "1-2 sentence factual summary of their experience / academic background",
    "education_overview": "Factual overview of degrees, qualifications, and certifications"
  }},
  "summary_evaluation": {{
    "clarity_status": "Strong / Moderate / Needs Work",
    "evaluation": "Evaluation of how clearly the resume communicates career direction in their field",
    "missing_elements": ["Specific missing details appropriate to their profession"],
    "suggested_summary": "A concise, honest 2-sentence professional summary draft using ONLY real qualifications/skills/experience"
  }},
  "skill_groups": [
    {{
      "category": "Domain-specific category label (e.g. 'Pedagogy & Classroom Skills' for Teachers, OR 'Programming Languages' / 'Frameworks' for Software Engineers, OR 'Accounting & Compliance' for Finance)",
      "skills": ["Skill 1 from resume", "Skill 2 from resume"]
    }}
  ],
  "experience_analysis": {{
    "clarity_notes": "Observation on how work/teaching/internship/clinical roles and responsibilities are described",
    "missing_measurable_outcomes": ["Specific places where real scope/outcomes (e.g. class size, student pass rate, process efficiency, project scale, revenue, latency) could strengthen entries"],
    "tips": ["Actionable domain-relevant tip"]
  }},
  "projects_analysis": {{
    "contribution_clarity": "Assessment of projects, academic research, teaching initiatives, case studies, or practical work (or guidance suited to their field if none are listed)",
    "recommendations": ["Concrete domain-appropriate improvements"]
  }},
  "education_certifications": {{
    "notes": "Observation on academic degrees, licenses, eligibility exams, and certifications",
    "suggestions": ["Relevant credentials or presentation improvements for their field"]
  }},
  "ats_readability": {{
    "estimated_score": 76,
    "label": "Estimated Readability Indicator",
    "disclaimer": "This is an indicative readability and completeness estimate — not an official commercial ATS score.",
    "section_completeness": "Summary of which core resume sections for this profession are complete or thin",
    "formatting_observations": ["..."],
    "jd_alignment_notes": "Notes on alignment with provided JD if any, otherwise domain keyword observations"
  }},
  "strengths": ["..."],
  "weaknesses": ["..."],
  "improvement_suggestions": ["Practical actionable step 1", "..."],
  "rewrite_suggestions": [
    {{
      "section": "Experience / Summary / Initiative / Project",
      "original": "Brief quote or description of existing weak line",
      "improved": "Clearer, stronger domain-appropriate wording without inventing fake numbers or skills",
      "why": "Short reason why this reads better"
    }}
  ]
}}"""

    user = f"Extracted Resume Data:\n{json.dumps(safe_resume, ensure_ascii=False, indent=2)}"
    if jd:
        user += f"\n\nOptional Target Job Description:\n{jd[:2500]}"

    try:
        max_tok = 2400 if str(ai_prefs.get("language") or "").lower() in ("hi", "bilingual") else 1900
        raw = llm_json(system, user, max_tokens=max_tok)
        raw_dict = raw if isinstance(raw, dict) else {}

        # Ensure backward-compatible categorized_skills dict alongside dynamic skill_groups
        skill_groups = raw_dict.get("skill_groups")
        cat_skills = raw_dict.get("categorized_skills")
        norm_groups = []
        if isinstance(skill_groups, list):
            for g in skill_groups:
                if isinstance(g, dict) and g.get("category") and isinstance(g.get("skills"), list):
                    clean_s = [str(s).strip() for s in g["skills"] if str(s).strip()]
                    if clean_s:
                        norm_groups.append({"category": str(g["category"]).strip(), "skills": clean_s})
        if not norm_groups and isinstance(cat_skills, dict):
            for k, v in cat_skills.items():
                if isinstance(v, list) and v:
                    label = str(k).replace("_", " ").title()
                    norm_groups.append({"category": label, "skills": [str(x).strip() for x in v if str(x).strip()]})
        raw_dict["skill_groups"] = norm_groups

        if not isinstance(cat_skills, dict) or not any(cat_skills.values()):
            raw_dict["categorized_skills"] = {
                g["category"]: g["skills"] for g in norm_groups
            }

        validated = ResumeAnalysisReport(**raw_dict).model_dump()
        if not validated.get("detected_domain"):
            validated["detected_domain"] = resume.get("detected_field") or "General Professional"

        ats = validated.get("ats_readability") or {}
        try:
            ats["estimated_score"] = max(0, min(100, int(round(float(ats.get("estimated_score", 68))))))
        except (TypeError, ValueError):
            ats["estimated_score"] = 68
        ats.setdefault("disclaimer", "Indicative readability & completeness estimate — not an official commercial ATS score.")
        validated["ats_readability"] = ats
        _set("resume_analysis", validated)
        return jsonify(validated)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── Universal AI Job Matcher ─────────────────────────────────────────
@app.route("/api/job-match", methods=["GET", "POST"])
def api_job_match():
    ai_prefs = {}
    if request.method == "GET":
        cached = _get("job_matches")
        if cached:
            return jsonify(cached)
        resume = _get("resume")
        if not resume:
            return jsonify({"error": "No resume uploaded yet"}), 400
    else:
        body = request.get_json(silent=True) or {}
        ai_prefs = body.get("ai_prefs") or {}
        resume = _get("resume") or body.get("resume")
        if not resume:
            return jsonify({"error": "No resume uploaded yet"}), 400
        _set("resume", resume)

    style_note = build_ai_style_instruction(ai_prefs)
    system = f"""You are an expert multi-industry career advisor. Based on the candidate's resume (which can be from ANY field — Teaching/Education, Software/Frontend/Backend/Full-Stack, Data/AI, Finance/Accounting, Healthcare, Marketing, Design, Core Engineering, HR, Law, Operations, etc.),
recommend the top 6 most suitable career roles strictly aligned with their actual background and transferable strengths (estimated role suitability — NOT live external job postings).
For each role provide these exact fields:
- "title": job title (keep it clear, 2-5 words)
- "category": role domain (e.g. "Education & Teaching", "Full Stack Engineering", "Finance & Accounting", "Healthcare", "Marketing", "Data & AI", "Design")
- "match_score": estimated compatibility number between 0 and 100
- "reason": a 1-2 sentence honest explanation referencing their actual background
- "required_skills": array of domain skill strings
- "matching_skills": array of skill strings the candidate already has
- "missing_skills": array of skill/qualification strings the candidate should develop
- "next_step": 1 short actionable step to become more competitive for this role
{style_note}

CRITICAL RULES:
- Return ONLY valid JSON array
- Do NOT force IT/software roles if the resume belongs to a non-tech field!
- Do NOT use trailing commas"""
    user = f"Resume data:\n{json.dumps(resume, ensure_ascii=False, indent=2)}"
    try:
        max_tok = 1700 if str(ai_prefs.get("language") or "").lower() in ("hi", "bilingual") else 1350
        data = llm_json(system, user, max_tokens=max_tok)
        if isinstance(data, list):
            normalized = []
            for item in data:
                if not isinstance(item, dict):
                    continue
                score = item.get("match_score") if item.get("match_score") is not None else item.get("match", 0)
                try:
                    score = max(0, min(100, int(round(float(score)))))
                except (TypeError, ValueError):
                    score = 0
                item["match_score"] = score
                item["match"] = score
                normalized.append(item)
            data = normalized
        _set("job_matches", data)
        return jsonify(data)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── Universal Skill Gap Analysis ────────────────────────────────────
@app.route("/api/skill-gap", methods=["GET", "POST"])
def api_skill_gap():
    body = request.get_json(silent=True) or {}
    resume = _get("resume") or body.get("resume")
    if not resume:
        return jsonify({"error": "No resume uploaded yet"}), 400
    _set("resume", resume)

    default_role = infer_default_role(resume)
    job_title = (
        body.get("job_title")
        or body.get("role")
        or request.args.get("role")
        or default_role
    ).strip() or default_role
    ai_prefs = body.get("ai_prefs") or {}
    style_note = build_ai_style_instruction(ai_prefs)

    system = f"""You are a multi-industry career skill gap analyst. For the target role "{job_title}" (in whatever field it belongs to — Teaching, Software, Finance, Healthcare, Marketing, Design, Engineering, etc.),
compare real-world required competencies/qualifications with the candidate's resume without inventing skills they don't have.
{style_note}

Return ONLY valid JSON:
{{
  "job_title": "{job_title}",
  "overall_match": 80,
  "have": [{{"skill": "Skill/Qualification Name", "level": "Present in resume", "category": "Domain Category"}}],
  "missing": [{{"skill": "Missing Skill/Credential", "importance": "High", "category": "Domain Category", "learn_time": "2-4 weeks"}}],
  "learning_sequence": ["Step 1: ...", "Step 2: ...", "Step 3: ..."],
  "recommendations": ["Practical domain recommendation 1", "Practical domain recommendation 2"]
}}"""
    user = f"Resume:\n{json.dumps(resume, ensure_ascii=False, indent=2)}"
    try:
        max_tok = 1200 if str(ai_prefs.get("language") or "").lower() in ("hi", "bilingual") else 950
        data = llm_json(system, user, max_tokens=max_tok)
        if isinstance(data, dict):
            score = data.get("overall_match") if data.get("overall_match") is not None else data.get("match_score", 0)
            try:
                score = max(0, min(100, int(round(float(score)))))
            except (TypeError, ValueError):
                score = 0
            data["overall_match"] = score
            data["match_score"] = score
            have = data.get("have") or data.get("matching_skills") or []
            missing = data.get("missing") or data.get("missing_skills") or []
            data["have"] = have
            data["missing"] = missing
            data["matching_skills"] = have
            data["missing_skills"] = missing
        _set("skill_gap", data)
        return jsonify(data)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── Universal Interview Prep (6 Categories + Practice Feedback) ─────
@app.route("/api/interview-prep", methods=["GET", "POST"])
def api_interview_prep():
    body = request.get_json(silent=True) or {}
    resume = _get("resume") or body.get("resume")
    if not resume:
        return jsonify({"error": "No resume uploaded yet"}), 400
    _set("resume", resume)

    default_role = infer_default_role(resume)
    job_title = (
        body.get("job_title")
        or body.get("role")
        or request.args.get("role")
        or default_role
    ).strip() or default_role
    jd = str(body.get("job_description") or "").strip()
    ai_prefs = body.get("ai_prefs") or {}
    style_note = build_ai_style_instruction(ai_prefs)

    user_ctx = f"Resume:\n{json.dumps(resume, ensure_ascii=False, indent=2)}"
    if jd:
        user_ctx += f"\n\nJob Description:\n{jd[:1800]}"

    category_descriptions = {
        "technical": f"Core Domain / Subject-Matter / Technical Mastery questions specifically for '{job_title}' (e.g. subject pedagogy & curriculum for teachers, accounting/finance rules for commerce, clinical care for healthcare, design principles for designers, or coding/architecture for software roles)",
        "resume_based": "Questions probing the candidate's actual work/teaching/internship experience, qualifications, and career progression on their resume",
        "project_based": "Questions exploring practical projects, teaching initiatives, academic work, case studies, or achievements mentioned in their resume",
        "scenario_based": f"Realistic workplace, classroom, client, clinical, or engineering situational scenarios for '{job_title}'",
        "behavioral": "Behavioral competency questions (teamwork, conflict resolution, adaptability, leadership) using STAR method",
        "hr_behavioral": "General HR, motivation, role expectations, and career goal questions",
    }

    def gen_batch(category):
        schema = {
            "technical": '{"technical":[{"question":"...","topic":"...","difficulty":"Easy/Medium/Hard","what_interviewer_tests":"...","answer_structure":"...","tips":"...","suggested_answer":"..."}]}',
            "resume_based": '{"resume_based":[{"question":"...","context":"...","what_interviewer_tests":"...","answer_structure":"...","tips":"...","suggested_answer":"..."}]}',
            "project_based": '{"project_based":[{"question":"...","project":"...","what_interviewer_tests":"...","answer_structure":"...","tips":"...","suggested_answer":"..."}]}',
            "scenario_based": '{"scenario_based":[{"question":"...","topic":"...","difficulty":"Medium/Hard","what_interviewer_tests":"...","answer_structure":"...","tips":"...","suggested_answer":"..."}]}',
            "behavioral": '{"behavioral":[{"question":"...","category":"...","what_interviewer_tests":"...","answer_structure":"STAR method outline","tips":"...","suggested_answer":"..."}]}',
            "hr_behavioral": '{"hr_behavioral":[{"question":"...","category":"...","what_interviewer_tests":"...","answer_structure":"...","tips":"...","suggested_answer":"..."}]}',
        }
        count = 4 if category == "technical" else 3
        system = f"""You are an expert multi-industry interview coach. Based on the candidate's resume
and target role "{job_title}", generate {count} interview questions for: {category_descriptions[category]}.
{style_note}
Return ONLY valid JSON matching this exact shape:
{schema[category]}

STRICT RULES:
- Keep every field concise (1-2 sentences max).
- Tailor strictly to "{job_title}" and the candidate's real domain (do NOT ask coding questions for non-tech roles!).
- No extra text, no trailing commas."""
        try:
            max_tok = 1100 if str(ai_prefs.get("language") or "").lower() in ("hi", "bilingual") else 880
            part = llm_json(system, user_ctx, max_tokens=max_tok)
            return part.get(category, []) if isinstance(part, dict) else []
        except Exception:
            return []

    categories = ["technical", "resume_based", "project_based", "scenario_based", "behavioral", "hr_behavioral"]
    try:
        with ThreadPoolExecutor(max_workers=6) as executor:
            results = list(executor.map(gen_batch, categories))
        data = dict(zip(categories, results))
        data["job_title"] = job_title
        _set("interview_prep", data)
        return jsonify(data)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/interview-feedback", methods=["POST"])
def api_interview_feedback():
    body = request.get_json(silent=True) or {}
    question = str(body.get("question") or "").strip()
    answer = str(body.get("answer") or "").strip()
    role = str(body.get("job_title") or "Professional").strip()
    if not question or len(answer) < 5:
        return jsonify({"error": "Please write a complete practice answer first."}), 400

    style_note = build_ai_style_instruction(body.get("ai_prefs"))
    system = f"""You are a helpful interview coach giving constructive practice feedback on a candidate's written answer for the role "{role}".
{style_note}
Return ONLY valid JSON:
{{
  "score_estimate": 78,
  "strengths": ["..."],
  "improvements": ["..."],
  "feedback": "2-sentence constructive critique",
  "improved_answer": "A cleaner, stronger example response appropriate for {role}",
  "disclaimer": "AI-generated practice feedback — not a guaranteed hiring judgment."
}}"""
    user = f"Question: {question}\n\nCandidate's Practice Answer:\n{answer}"
    try:
        data = llm_json(system, user, max_tokens=750)
        if isinstance(data, dict):
            try:
                data["score_estimate"] = max(0, min(100, int(round(float(data.get("score_estimate", 65))))))
            except (TypeError, ValueError):
                data["score_estimate"] = 65
            data.setdefault("disclaimer", "AI-generated practice feedback — not a guaranteed hiring judgment.")
        return jsonify(data)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── Universal JD Matcher ────────────────────────────────────────────
@app.route("/api/jd-match", methods=["POST"])
def api_jd_match():
    body = request.get_json(silent=True) or {}
    resume = _get("resume") or body.get("resume")
    if not resume:
        return jsonify({"error": "No resume uploaded yet"}), 400
    _set("resume", resume)

    jd = (body.get("job_description") or "").strip()
    if not jd:
        return jsonify({"error": "Job description is required"}), 400
    ai_prefs = body.get("ai_prefs") or {}
    style_note = build_ai_style_instruction(ai_prefs)

    system = f"""You are an expert multi-industry recruiter (covering Education/Teaching, IT/Software, Finance, Healthcare, Marketing, Design, Core Engineering, HR, Operations, etc.). Compare the candidate's resume with the job description honestly.
Clearly distinguish skills/qualifications already proven on the resume vs keywords/skills recommended to acquire or highlight legitimately (do NOT advise faking credentials or skills).
{style_note}

Return ONLY valid JSON:
{{
  "match_percentage": 78,
  "verdict": "green",
  "verdict_label": "Estimated Strong Alignment",
  "verdict_reason": "...",
  "disclaimer": "Estimated alignment indicator — not an official employer ATS score.",
  "matching_skills": ["..."],
  "missing_skills": ["..."],
  "missing_keywords": ["..."],
  "experience_match": "Strong / Moderate / Developing",
  "education_match": "Meets Requirements / Partial / Exceeds",
  "keyword_coverage": "75%",
  "strengths": ["..."],
  "weaknesses": ["..."],
  "recommendations": ["..."]
}}"""
    user = f"Resume:\n{json.dumps(resume, ensure_ascii=False, indent=2)}\n\nJob Description:\n{jd}"
    try:
        max_tok = 1200 if str(ai_prefs.get("language") or "").lower() in ("hi", "bilingual") else 950
        data = llm_json(system, user, max_tokens=max_tok)
        if isinstance(data, dict):
            score = data.get("match_percentage") if data.get("match_percentage") is not None else data.get("match_score", 0)
            try:
                score = max(0, min(100, int(round(float(score)))))
            except (TypeError, ValueError):
                score = 0
            data["match_percentage"] = score
            data["match_score"] = score
            data.setdefault("disclaimer", "Estimated alignment indicator — not an official employer ATS score.")
        _set("jd_match", data)
        return jsonify(data)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── HR: Create, List, Edit, Delete Jobs ─────────────────────────────
@app.route("/api/hr/job", methods=["POST"])
def api_hr_create_job():
    body = request.get_json(silent=True)
    if not body:
        return jsonify({"error": "No data provided"}), 400
    jobs = _get_list("hr_jobs")
    next_id = max((j.get("id", 0) for j in jobs), default=0) + 1
    status = str(body.get("status") or "Open").strip()
    if status not in ("Open", "Paused", "Closed"):
        status = "Open"
    job = {
        "id": next_id,
        "title": str(body.get("title", "")).strip(),
        "company": str(body.get("company", "")).strip(),
        "description": str(body.get("description", "")).strip(),
        "required_skills": body.get("required_skills", []),
        "preferred_skills": body.get("preferred_skills", []),
        "experience_required": body.get("experience_required", 0),
        "education": str(body.get("education", "")).strip(),
        "status": status,
    }
    jobs.append(job)
    _set("hr_jobs", jobs)
    return jsonify(job)


@app.route("/api/hr/job/<int:jid>", methods=["PUT"])
def api_hr_update_job(jid):
    body = request.get_json(silent=True) or {}
    jobs = _get_list("hr_jobs")
    updated = None
    for j in jobs:
        if j.get("id") == jid:
            for field in ("title", "company", "description", "required_skills", "preferred_skills", "experience_required", "education", "status"):
                if field in body:
                    j[field] = body[field]
            if j.get("status") not in ("Open", "Paused", "Closed"):
                j["status"] = "Open"
            updated = j
            break
    if not updated:
        if body.get("title"):
            updated = {
                "id": jid,
                "title": str(body.get("title", "")).strip(),
                "company": str(body.get("company", "")).strip(),
                "description": str(body.get("description", "")).strip(),
                "required_skills": body.get("required_skills", []),
                "preferred_skills": body.get("preferred_skills", []),
                "experience_required": body.get("experience_required", 0),
                "education": str(body.get("education", "")).strip(),
                "status": body.get("status") if body.get("status") in ("Open", "Paused", "Closed") else "Open",
            }
            jobs.append(updated)
        else:
            return jsonify({"error": "Job not found"}), 404
    _set("hr_jobs", jobs)
    return jsonify(updated)


@app.route("/api/hr/jobs", methods=["GET"])
def api_hr_list_jobs():
    return jsonify(_get_list("hr_jobs"))


@app.route("/api/hr/job/<int:jid>", methods=["DELETE"])
def api_hr_delete_job(jid):
    jobs = [j for j in _get_list("hr_jobs") if j.get("id") != jid]
    _set("hr_jobs", jobs)
    return jsonify({"ok": True})


# ── HR: Upload & List Candidate Resumes ─────────────────────────────
@app.route("/api/hr/upload-candidate", methods=["POST"])
def api_hr_upload_candidate():
    if "resume" not in request.files:
        return jsonify({"error": "No file uploaded"}), 400
    file = request.files["resume"]
    if not file.filename:
        return jsonify({"error": "No file selected"}), 400
    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    if ext not in ("pdf", "docx", "txt"):
        return jsonify({"error": "Only PDF, DOCX, and TXT files are supported"}), 400
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=f".{ext}") as tmp:
            file.save(tmp.name)
            tmp_path = tmp.name
        resume_text = read_resume(tmp_path)
        if not is_likely_resume(resume_text):
            return jsonify({"error": "This file doesn't appear to be a resume. Please upload a valid resume (PDF or DOCX)."}), 400
        parsed = parse_resume(resume_text)
        candidates = _get_list("hr_candidates")
        candidate = enrich_resume(parsed.model_dump())
        next_id = max((c.get("id", 0) for c in candidates), default=0) + 1
        candidate["id"] = next_id
        candidate["filename"] = file.filename
        candidates.append(candidate)
        _set("hr_candidates", candidates)
        return jsonify(candidate)
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass


@app.route("/api/hr/candidates", methods=["GET"])
def api_hr_list_candidates():
    return jsonify(_get_list("hr_candidates"))


@app.route("/api/hr/candidate/<int:cid>", methods=["DELETE"])
def api_hr_delete_candidate(cid):
    candidates = [c for c in _get_list("hr_candidates") if c.get("id") != cid]
    _set("hr_candidates", candidates)
    return jsonify({"ok": True})


# ── HR: Match Candidates to Job (Any Industry) ──────────────────────
@app.route("/api/hr/match", methods=["POST"])
def api_hr_match():
    body = request.get_json(silent=True) or {}
    job_id = body.get("job_id")
    jobs = _get_list("hr_jobs") or (body.get("jobs") or [])
    candidates = _get_list("hr_candidates") or (body.get("candidates") or [])
    job = body.get("job")
    if not job:
        for j in jobs:
            if j.get("id") == job_id:
                job = j
                break
    if not job:
        return jsonify({"error": "No jobs created yet" if not jobs else "Job not found"}), 400 if not jobs else 404
    if not candidates:
        return jsonify({"error": "No candidates uploaded yet"}), 400

    style_note = build_ai_style_instruction(body.get("ai_prefs"))
    safe_candidates = [
        {
            "id": c.get("id"),
            "name": c.get("name"),
            "detected_field": c.get("detected_field", ""),
            "total_experience_years": c.get("total_experience_years", 0),
            "skills": c.get("skills", []),
            "education": c.get("education", []),
            "experience": c.get("experience", []),
            "projects": c.get("projects", []),
            "certifications": c.get("certifications", []),
        }
        for c in candidates
    ]

    system = f"""You are an ethical, transparent multi-industry AI recruiting assistant (supporting Education, IT/Software, Healthcare, Finance, Marketing, Design, Core Engineering, etc.). Rank candidates strictly on job-relevant skills, qualifications, education, projects/initiatives, and experience.
NEVER infer protected personal characteristics. Provide clear, explainable rationale for human recruiter review.
{style_note}

For each candidate provide:
- id: candidate id
- name: candidate name
- match: estimated match percentage (0-100)
- category: "strong" or "potential" or "weak"
- experience_alignment: "Meets Requirement" / "Exceeds" / "Below Requirement"
- reason: 1-2 sentence explainable rationale
- matching_skills: skills/qualifications that match the job
- missing_skills: required skills/qualifications that are missing
Return ONLY valid JSON as an array sorted by match score descending."""
    user = f"Job:\n{json.dumps(job, ensure_ascii=False, indent=2)}\n\nCandidates:\n{json.dumps(safe_candidates, ensure_ascii=False, indent=2)}"
    try:
        data = llm_json(system, user, max_tokens=1300)
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict):
                    try:
                        item["match"] = max(0, min(100, int(round(float(item.get("match", 0))))))
                    except (TypeError, ValueError):
                        item["match"] = 0
        _set("hr_matches", data)
        return jsonify(data)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── HR: Candidate Detail ────────────────────────────────────────────
@app.route("/api/hr/candidate/<int:cid>", methods=["GET"])
def api_hr_candidate_detail(cid):
    candidates = _get_list("hr_candidates")
    for c in candidates:
        if c.get("id") == cid:
            return jsonify(c)
    return jsonify({"error": "Candidate not found"}), 404


# ── HR: Compare Candidates ──────────────────────────────────────────
@app.route("/api/hr/compare", methods=["POST"])
def api_hr_compare():
    body = request.get_json(silent=True) or {}
    ids = body.get("candidate_ids", [])
    candidates = _get_list("hr_candidates") or (body.get("candidates") or [])
    selected = [c for c in candidates if c.get("id") in ids]
    if len(selected) < 2:
        return jsonify({"error": "Select at least 2 candidates"}), 400
    style_note = build_ai_style_instruction(body.get("ai_prefs"))
    safe_selected = [
        {
            "id": c.get("id"),
            "name": c.get("name"),
            "detected_field": c.get("detected_field", ""),
            "total_experience_years": c.get("total_experience_years", 0),
            "skills": c.get("skills", []),
            "education": c.get("education", []),
            "experience": c.get("experience", []),
            "projects": c.get("projects", []),
            "certifications": c.get("certifications", []),
        }
        for c in selected
    ]
    system = f"""Compare these candidates side by side based strictly on domain skills, qualifications, education, projects/initiatives, and experience.
{style_note}
Return ONLY valid JSON:
{{
  "comparison": [
    {{
      "candidate_id": 1,
      "name": "...",
      "strengths": ["..."],
      "weaknesses": ["..."],
      "best_for": "...",
      "score": 85
    }}
  ],
  "recommendation": "Balanced, explainable recommendation for human recruiter decision..."
}}"""
    user = f"Candidates:\n{json.dumps(safe_selected, ensure_ascii=False, indent=2)}"
    try:
        data = llm_json(system, user, max_tokens=1100)
        return jsonify(data)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── HR: Real Hiring Analytics ───────────────────────────────────────
@app.route("/api/hr/analytics", methods=["GET"])
def api_hr_analytics():
    jobs = _get_list("hr_jobs")
    candidates = _get_list("hr_candidates")
    matches = _get_list("hr_matches")

    skill_counts: Dict[str, int] = {}
    exp_buckets = {"0-1 yrs": 0, "2-4 yrs": 0, "5+ yrs": 0}
    for c in candidates:
        for s in (c.get("skills") or []):
            key = str(s).strip()
            if key:
                skill_counts[key] = skill_counts.get(key, 0) + 1
        yrs = float(c.get("total_experience_years") or 0)
        if yrs < 2:
            exp_buckets["0-1 yrs"] += 1
        elif yrs < 5:
            exp_buckets["2-4 yrs"] += 1
        else:
            exp_buckets["5+ yrs"] += 1

    top_skills = sorted(
        [{"skill": k, "count": v} for k, v in skill_counts.items()],
        key=lambda x: x["count"],
        reverse=True,
    )[:10]

    tier_counts = {
        "strong": sum(1 for m in matches if m.get("category") == "strong"),
        "potential": sum(1 for m in matches if m.get("category") == "potential"),
        "weak": sum(1 for m in matches if m.get("category") == "weak"),
    }

    return jsonify({
        "total_jobs": len(jobs),
        "open_jobs": sum(1 for j in jobs if j.get("status", "Open") == "Open"),
        "total_candidates": len(candidates),
        "top_skills": top_skills,
        "experience_buckets": exp_buckets,
        "tier_counts": tier_counts,
        "matches_count": len(matches),
    })


init_assessment(_get, _set, _sid, lambda *a, **kw: llm_json(*a, **kw))
app.register_blueprint(assessment_bp)


if __name__ == "__main__":
    app.run(debug=True, port=5000)
