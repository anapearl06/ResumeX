import time
import uuid
from flask import Blueprint, current_app, jsonify, render_template, request

from assessment_engine import (
    ROLE_CATALOG,
    ROUND_CONFIG,
    SKILL_CATALOG,
    compute_dashboard_summary,
    compute_job_readiness,
    evaluate_mock_interview_answer,
    evaluate_submission,
    generate_assessment_questions,
    generate_mock_interview_session,
    load_server_assessment_state,
    persist_server_assessment_state,
    sanitize_assessment_for_client,
    seal_payload,
    unseal_payload,
    update_proficiencies,
)

assessment_bp = Blueprint("assessment", __name__)

_deps = {}


def init_assessment(get_fn, set_fn, sid_fn, llm_json_fn):
    _deps["get"] = get_fn
    _deps["set"] = set_fn
    _deps["sid"] = sid_fn
    _deps["llm_json"] = llm_json_fn


def _secret() -> str:
    return str(current_app.secret_key or "resumex-session-secret-v1")


def _state():
    sid = _deps["sid"]()
    state = _deps["get"]("assessment_state")
    if state is None:
        loaded = load_server_assessment_state(sid)
        state = loaded if isinstance(loaded, dict) else {}
        _deps["set"]("assessment_state", state)
    state.setdefault("active_tests", {})
    state.setdefault("results", {})
    state.setdefault("history", [])
    state.setdefault("proficiencies", {})
    state.setdefault("readiness", None)
    state.setdefault("mock_sessions", {})
    return sid, state


def _save_state(sid: str, state: dict):
    _deps["set"]("assessment_state", state)
    persist_server_assessment_state(sid, state)


def _merge_client_history(state: dict, client_hist, client_profs):
    """Hydrate cold Vercel serverless instance with client-cached history if server memory restarted."""
    if isinstance(client_hist, list) and client_hist and not state["history"]:
        state["history"] = [h for h in client_hist if isinstance(h, dict) and h.get("assessment_id")]
    if isinstance(client_profs, dict) and client_profs and not state["proficiencies"]:
        state["proficiencies"] = client_profs
    elif isinstance(client_profs, list) and client_profs and not state["proficiencies"]:
        state["proficiencies"] = {p["topic"]: p for p in client_profs if isinstance(p, dict) and p.get("topic")}


# ── Page Routes ──────────────────────────────────────────────────────

@assessment_bp.route("/candidate/assessment")
def page_dashboard():
    return render_template("candidate/assessment_dashboard.html", active="assessment")


@assessment_bp.route("/candidate/assessment/create")
def page_create():
    return render_template("candidate/assessment_create.html", active="assessment")


@assessment_bp.route("/candidate/assessment/take/<aid>")
def page_take(aid):
    return render_template("candidate/assessment_take.html", aid=aid, active="assessment")


@assessment_bp.route("/candidate/assessment/result/<aid>")
def page_result(aid):
    return render_template("candidate/assessment_result.html", aid=aid, active="assessment")


@assessment_bp.route("/candidate/assessment/mock-interview")
def page_mock_interview():
    return render_template("candidate/assessment_mock.html", active="assessment")


# ── API Endpoints ────────────────────────────────────────────────────

@assessment_bp.route("/api/assessment/dashboard", methods=["GET", "POST"])
def api_dashboard():
    sid, state = _state()
    body = request.get_json(silent=True) or {} if request.method == "POST" else {}
    _merge_client_history(state, body.get("history"), body.get("proficiencies"))

    resume = _deps["get"]("resume") or body.get("resume")
    if resume and not _deps["get"]("resume"):
        _deps["set"]("resume", resume)

    readiness = state.get("readiness") or body.get("readiness")
    summary = compute_dashboard_summary(
        state["history"], state["proficiencies"], resume, readiness
    )
    resume_skills = list((resume or {}).get("skills") or [])
    merged_skills = []
    seen = set()
    for s in resume_skills + SKILL_CATALOG:
        key = str(s).strip().lower()
        if key and key not in seen:
            seen.add(key)
            merged_skills.append(str(s).strip())

    # Prepend candidate's detected role if not already in ROLE_CATALOG
    role_list = list(ROLE_CATALOG)
    detected_role = str((resume or {}).get("detected_role") or "").strip()
    if detected_role and all(r.lower() != detected_role.lower() for r in role_list):
        role_list.insert(0, detected_role)

    return jsonify({
        "summary": summary,
        "proficiencies": sorted(state["proficiencies"].values(), key=lambda x: x["score"], reverse=True),
        "history": list(reversed(state["history"])),
        "readiness": readiness,
        "has_resume": bool(resume),
        "resume_skills": resume_skills,
        "skill_catalog": merged_skills,
        "role_catalog": role_list,
        "round_config": ROUND_CONFIG,
    })


@assessment_bp.route("/api/assessment/generate", methods=["POST"])
def api_generate():
    sid, state = _state()
    body = request.get_json(silent=True) or {}

    now = time.time()
    last_ts = float(_deps["get"]("last_assessment_gen_ts") or 0)
    if now - last_ts < 3:
        return jsonify({"error": "Please wait a moment before generating another assessment."}), 429

    mode = str(body.get("mode") or "skill").strip().lower()
    if mode not in ("resume", "skill", "role", "custom"):
        return jsonify({"error": "Invalid assessment mode."}), 400

    resume = _deps["get"]("resume") or body.get("resume")
    if resume and not _deps["get"]("resume"):
        _deps["set"]("resume", resume)

    if mode == "resume" and not resume:
        return jsonify({"error": "Please upload your resume first to take a resume-based assessment."}), 400

    skills = [str(s).strip() for s in (body.get("skills") or []) if str(s).strip()][:8]
    target_role = str(body.get("target_role") or "").strip()
    ai_prefs = body.get("ai_prefs") or {}

    if mode == "skill" and not skills:
        return jsonify({"error": "Select at least one skill for a Skill-Based Assessment."}), 400
    if mode == "role" and not target_role:
        return jsonify({"error": "Select a target job role for a Role-Based Assessment."}), 400
    if mode == "custom" and not skills and not target_role:
        return jsonify({"error": "Specify at least one skill or target role for a Custom Assessment."}), 400

    try:
        round_num = max(1, min(4, int(body.get("round") or 1)))
    except (TypeError, ValueError):
        round_num = 1

    try:
        num_questions = max(3, min(15, int(body.get("num_questions") or 8)))
    except (TypeError, ValueError):
        num_questions = 8

    try:
        time_minutes = max(3, min(60, int(body.get("time_limit_minutes") or 12)))
    except (TypeError, ValueError):
        time_minutes = 12

    difficulty = str(body.get("difficulty") or ROUND_CONFIG[round_num]["difficulty"]).strip()
    if difficulty not in ("Basic", "Intermediate", "Advanced", "Practical"):
        difficulty = ROUND_CONFIG[round_num]["difficulty"]

    format_pref = str(body.get("format_pref") or "balanced").strip().lower()
    if format_pref not in ("balanced", "objective", "practical", "subjective"):
        format_pref = "balanced"

    config = {
        "mode": mode,
        "round": round_num,
        "num_questions": num_questions,
        "difficulty": difficulty,
        "skills": skills,
        "target_role": target_role,
        "format_pref": format_pref,
        "ai_prefs": ai_prefs,
    }

    _deps["set"]("last_assessment_gen_ts", now)

    try:
        questions = generate_assessment_questions(_deps["llm_json"], config, resume)
    except Exception as e:
        return jsonify({"error": f"Failed to generate questions: {str(e)}"}), 500

    aid = uuid.uuid4().hex[:12]
    started_at = int(time.time())
    time_limit_sec = time_minutes * 60
    expires_at = started_at + time_limit_sec
    total_marks = sum(int(q.get("marks", 5)) for q in questions)

    if mode == "resume":
        field_lbl = str((resume or {}).get("detected_role") or (resume or {}).get("detected_field") or "Resume").strip()
        title = f"{field_lbl[:28]} · {ROUND_CONFIG[round_num]['short']}"
    elif mode == "skill":
        title = f"{', '.join(skills[:3])}{'...' if len(skills) > 3 else ''} · {ROUND_CONFIG[round_num]['short']}"
    elif mode == "role":
        title = f"{target_role} · {ROUND_CONFIG[round_num]['short']}"
    else:
        label = ", ".join(skills[:2]) if skills else target_role
        title = f"Custom: {label} ({difficulty})"

    assessment = {
        "assessment_id": aid,
        "session_id": sid,
        "title": title,
        "mode": mode,
        "round": round_num,
        "difficulty": difficulty,
        "skills": skills,
        "target_role": target_role,
        "time_limit_seconds": time_limit_sec,
        "started_at": started_at,
        "expires_at": expires_at,
        "total_marks": total_marks,
        "submitted": False,
        "ai_prefs": ai_prefs,
        "questions": questions,
    }

    state["active_tests"][aid] = assessment
    _save_state(sid, state)

    client_payload = sanitize_assessment_for_client(assessment)
    # Encrypted + HMAC-signed token so stateless Vercel containers can grade reliably without exposing answers
    client_payload["sealed_token"] = seal_payload(_secret(), assessment)
    return jsonify(client_payload)


@assessment_bp.route("/api/assessment/test/<aid>", methods=["GET"])
def api_get_test(aid):
    sid, state = _state()
    assessment = state["active_tests"].get(aid)
    if not assessment:
        if aid in state["results"]:
            return jsonify({"error": "This assessment has already been submitted.", "submitted": True, "assessment_id": aid}), 409
        return jsonify({"error": "Assessment not found on this server instance."}), 404

    if assessment.get("submitted"):
        return jsonify({"error": "This assessment has already been submitted.", "submitted": True, "assessment_id": aid}), 409

    out = sanitize_assessment_for_client(assessment)
    out["sealed_token"] = seal_payload(_secret(), assessment)
    return jsonify(out)


@assessment_bp.route("/api/assessment/submit/<aid>", methods=["POST"])
def api_submit_test(aid):
    sid, state = _state()
    body = request.get_json(silent=True) or {}
    _merge_client_history(state, body.get("history"), body.get("proficiencies"))

    assessment = state["active_tests"].get(aid)
    if not assessment:
        if aid in state["results"]:
            return jsonify(state["results"][aid])
        # Stateless Vercel serverless fallback: verify & unseal encrypted assessment payload
        unsealed = unseal_payload(_secret(), body.get("sealed_token") or "")
        if unsealed and unsealed.get("assessment_id") == aid:
            assessment = unsealed
            state["active_tests"][aid] = assessment
        else:
            return jsonify({"error": "Assessment not found or expired on server."}), 404

    if assessment.get("submitted") and aid in state["results"]:
        return jsonify(state["results"][aid])

    answers = body.get("answers") or {}
    if not isinstance(answers, dict):
        return jsonify({"error": "Invalid answers payload."}), 400

    ai_prefs = body.get("ai_prefs") or assessment.get("ai_prefs") or {}

    try:
        result = evaluate_submission(_deps["llm_json"], assessment, answers, now_ts=time.time(), ai_prefs=ai_prefs)
    except Exception as e:
        return jsonify({"error": f"Evaluation failed: {str(e)}"}), 500

    assessment["submitted"] = True
    state["results"][aid] = result

    history_entry = {
        "assessment_id": aid,
        "title": result["title"],
        "mode": result["mode"],
        "round": result["round"],
        "difficulty": result["difficulty"],
        "skills": result.get("skills", []),
        "target_role": result.get("target_role", ""),
        "percentage": result["percentage"],
        "marks_obtained": result["marks_obtained"],
        "total_marks": result["total_marks"],
        "accuracy": result["accuracy"],
        "time_taken_seconds": result["time_taken_seconds"],
        "submitted_at": result["submitted_at"],
        "performance_level": result["performance_level"],
    }
    if not any(h.get("assessment_id") == aid for h in state["history"]):
        state["history"].append(history_entry)
    state["proficiencies"] = update_proficiencies(state["proficiencies"], result)
    _save_state(sid, state)

    result["updated_proficiencies"] = sorted(state["proficiencies"].values(), key=lambda x: x["score"], reverse=True)
    result["history_entry"] = history_entry
    return jsonify(result)


@assessment_bp.route("/api/assessment/result/<aid>", methods=["GET"])
def api_get_result(aid):
    sid, state = _state()
    result = state["results"].get(aid)
    if not result:
        return jsonify({"error": "Result not found in active server memory."}), 404
    return jsonify(result)


@assessment_bp.route("/api/assessment/history", methods=["GET"])
def api_history():
    sid, state = _state()
    return jsonify({
        "history": list(reversed(state["history"])),
        "proficiencies": sorted(state["proficiencies"].values(), key=lambda x: x["score"], reverse=True),
    })


@assessment_bp.route("/api/assessment/job-readiness", methods=["POST"])
def api_job_readiness():
    sid, state = _state()
    body = request.get_json(silent=True) or {}
    _merge_client_history(state, body.get("history"), body.get("proficiencies"))

    resume = _deps["get"]("resume") or body.get("resume")
    if resume and not _deps["get"]("resume"):
        _deps["set"]("resume", resume)

    default_role = str((resume or {}).get("detected_role") or "Professional").strip() or "Professional"
    target_role = str(body.get("target_role") or "").strip() or default_role

    if not resume and not state["history"]:
        return jsonify({"error": "Upload a resume or complete at least one assessment first."}), 400

    try:
        report = compute_job_readiness(
            _deps["llm_json"],
            resume=resume,
            proficiencies=state["proficiencies"],
            history=state["history"],
            target_role=target_role,
            ai_prefs=body.get("ai_prefs"),
        )
        state["readiness"] = report
        _save_state(sid, state)
        return jsonify(report)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@assessment_bp.route("/api/assessment/mock-interview/start", methods=["POST"])
def api_mock_start():
    sid, state = _state()
    body = request.get_json(silent=True) or {}

    resume = _deps["get"]("resume") or body.get("resume")
    if resume and not _deps["get"]("resume"):
        _deps["set"]("resume", resume)

    default_role = str((resume or {}).get("detected_role") or "Professional").strip() or "Professional"
    target_role = str(body.get("target_role") or "").strip() or default_role

    try:
        session_data = generate_mock_interview_session(
            _deps["llm_json"], resume, target_role, ai_prefs=body.get("ai_prefs")
        )
        state["mock_sessions"][session_data["session_id"]] = session_data
        _save_state(sid, state)

        client_questions = [
            {"id": q["id"], "category": q["category"], "question": q["question"]}
            for q in session_data["questions"]
        ]
        return jsonify({
            "session_id": session_data["session_id"],
            "role": session_data["role"],
            "mode": session_data["mode"],
            "questions": client_questions,
            "sealed_session": seal_payload(_secret(), session_data),
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@assessment_bp.route("/api/assessment/mock-interview/evaluate", methods=["POST"])
def api_mock_evaluate():
    sid, state = _state()
    body = request.get_json(silent=True) or {}
    session_id = str(body.get("session_id") or "").strip()
    qid = str(body.get("question_id") or "").strip()
    answer = str(body.get("answer") or "").strip()

    if not answer or len(answer) < 5:
        return jsonify({"error": "Please write a meaningful answer before submitting."}), 400

    mock_sess = state["mock_sessions"].get(session_id)
    if not mock_sess:
        unsealed = unseal_payload(_secret(), body.get("sealed_session") or "")
        if unsealed and unsealed.get("session_id") == session_id:
            mock_sess = unsealed
            state["mock_sessions"][session_id] = mock_sess
        else:
            return jsonify({"error": "Mock interview session expired. Please start a new session."}), 404

    q_obj = next((q for q in mock_sess["questions"] if q["id"] == qid), None)
    if not q_obj:
        return jsonify({"error": "Question not found in this mock session."}), 404

    try:
        eval_res = evaluate_mock_interview_answer(
            _deps["llm_json"],
            question=q_obj["question"],
            category=q_obj["category"],
            expected=q_obj.get("what_interviewer_looks_for", ""),
            answer=answer,
            role=mock_sess["role"],
            ai_prefs=body.get("ai_prefs"),
        )
        return jsonify(eval_res)
    except Exception as e:
        return jsonify({"error": str(e)}), 500
