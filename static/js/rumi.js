// ============================================================
// Rumi — Universal AI Career Companion (All Fields · EN / हिंदी / Bilingual)
// ============================================================
(function () {
  document.addEventListener('DOMContentLoaded', function () {
    const fab = document.getElementById('rumi-fab');
    const panel = document.getElementById('rumi-panel');
    const closeBtn = document.getElementById('rumi-close');
    const clearBtn = document.getElementById('rumi-clear');
    const msgBox = document.getElementById('rumi-messages');
    const promptsBox = document.getElementById('rumi-prompts');
    const form = document.getElementById('rumi-form');
    const input = document.getElementById('rumi-input');
    const sendBtn = document.getElementById('rumi-send');
    const langSel = document.getElementById('rumi-lang-quick');

    if (!fab || !panel) return;

    const path = window.location.pathname || '/';
    const portal = path.startsWith('/hr') ? 'hr' : (path.startsWith('/candidate') ? 'candidate' : 'landing');
    const storageKey = 'rumi_chat_' + portal;
    let sending = false;

    function syncLangDropdown() {
      const s = rxSettings.get();
      const val = s.ai_lang || s.ui_lang || 'en';
      langSel.value = ['en', 'hi', 'bilingual', 'hinglish'].includes(val) ? val : 'en';
    }
    syncLangDropdown();

    langSel.addEventListener('change', () => {
      rxSettings.update({ ai_lang: langSel.value });
      renderMessages();
      renderPrompts();
    });

    document.addEventListener('rx:settings-changed', () => {
      syncLangDropdown();
      renderMessages();
      renderPrompts();
    });

    function getHistory() {
      return rxState.get(storageKey, []);
    }

    function saveHistory(list) {
      rxState.set(storageKey, list.slice(-20));
    }

    function welcomeText() {
      const lang = langSel.value;
      if (portal === 'hr') {
        if (lang === 'hi') return 'नमस्ते! मैं Rumi हूँ — आपका AI भर्ती साथी। किसी भी क्षेत्र (शिक्षा, IT, फाइनेंस, हेल्थकेयर आदि) के उम्मीदवारों, शॉर्टलिस्ट स्कोर या इंटरव्यू सवालों के बारे में पूछें।';
        if (lang === 'bilingual') return 'Hi, I am Rumi — your AI companion for recruiting across all fields.\nनमस्ते! कैंडिडेट प्रोफाइल, शॉर्टलिस्ट रैंकिंग या इंटरव्यू सवालों के बारे में English या हिंदी में पूछें।';
        if (lang === 'hinglish') return 'Hi! Main Rumi hoon — aapka AI recruiting companion. Candidate pool, shortlisting scores, ya follow-up interview questions ke baare mein kuch bhi poochiye.';
        return 'Hi, I am Rumi — your AI companion for recruiting across any field. Ask me to summarize candidates, explain shortlist scores, compare qualifications, or suggest interview questions.';
      }
      if (lang === 'hi') return 'नमस्ते! मैं Rumi हूँ — आपका AI करियर साथी। आपका रिज्यूमे किसी भी क्षेत्र का हो (टीचिंग, सॉफ्टवेयर, फाइनेंस, हेल्थकेयर, आर्ट्स आदि), मुझसे विश्लेषण, सुधार या इंटरव्यू तैयारी के बारे में हिंदी में पूछें।';
      if (lang === 'bilingual') return 'Hi, I am Rumi — your AI career companion for every profession.\nनमस्ते! अपने रिज्यूमे विश्लेषण, स्किल गैप या इंटरव्यू तैयारी के बारे में English या हिंदी में कुछ भी पूछें।';
      if (lang === 'hinglish') return 'Hi! Main Rumi hoon — aapka AI career companion. Kisi bhi field ke resume analysis, ATS tips, skill gaps, ya interview prep ke baare mein kuch bhi poochiye.';
      return 'Hi, I am Rumi — your AI career companion across every profession (Teaching, Software, Finance, Healthcare, Design & more). Ask me about your resume analysis, skill gaps, assessments, or interview prep.';
    }

    function renderMessages() {
      const hist = getHistory();
      if (!hist.length) {
        msgBox.innerHTML = `<div class="rumi-msg assistant">${esc(welcomeText())}</div>`;
        return;
      }
      msgBox.innerHTML = hist.map(m =>
        `<div class="rumi-msg ${m.role === 'user' ? 'user' : 'assistant'}">${esc(m.content)}</div>`
      ).join('');
      msgBox.scrollTop = msgBox.scrollHeight;
    }

    function renderPrompts() {
      const show = rxSettings.get().rumi_suggestions !== false;
      if (!show) {
        promptsBox.style.display = 'none';
        return;
      }
      promptsBox.style.display = 'flex';
      const lang = langSel.value;
      let prompts = [];
      if (portal === 'hr') {
        prompts = lang === 'hi'
          ? ['उम्मीदवार पूल का सारांश दें', 'शॉर्टलिस्ट स्कोर समझाएँ', 'इंटरव्यू सवाल सुझाएँ']
          : ['Summarize candidate pool', 'Explain shortlist results', 'Suggest interview questions', 'हिंदी में समझाओ'];
      } else {
        prompts = lang === 'hi'
          ? ['मेरे रिज्यूमे की खूबियाँ और कमियाँ बताओ', 'रिज्यूमे और बेहतर कैसे बनाएँ?', '2 हफ्ते का तैयारी प्लान बनाओ']
          : ['Explain my resume strengths & gaps', 'मेरे रिज्यूमे को हिंदी में समझाओ', 'How can I improve my resume?', 'Suggest interview tips for my field'];
      }
      promptsBox.innerHTML = prompts.map(p =>
        `<button type="button" class="rumi-prompt-btn">${esc(p)}</button>`
      ).join('');
      promptsBox.querySelectorAll('.rumi-prompt-btn').forEach(btn => {
        btn.addEventListener('click', () => sendMessage(btn.textContent));
      });
    }

    function buildSafeContext() {
      if (portal === 'hr') {
        const jobs = (rxState.get('hr_jobs', []) || []).slice(0, 6).map(j => ({
          title: j.title, company: j.company, required_skills: j.required_skills, experience_required: j.experience_required, status: j.status || 'Open'
        }));
        const cands = (rxState.get('hr_candidates', []) || []).slice(0, 8).map(c => ({
          id: c.id, label: c.name || ('Candidate #' + c.id), field: c.detected_field || '', experience_years: c.total_experience_years, skills: (c.skills || []).slice(0, 12)
        }));
        const matches = (rxState.get('hr_matches', []) || []).slice(0, 8);
        return { page: path, jobs, candidates: cands, latest_matches: matches };
      }
      const res = rxState.get('resume');
      const safeResume = res ? {
        detected_field: res.detected_field || '',
        detected_role: res.detected_role || '',
        skills: (res.skills || []).slice(0, 25),
        education: (res.education || []).slice(0, 4),
        total_experience_years: res.total_experience_years,
        profile_strength: res.profile_strength,
        experience_roles: (res.experience || []).map(e => ({ role: e.role, company: e.company, duration: e.duration })),
        projects: (res.projects || []).slice(0, 6),
        certifications: (res.certifications || []).slice(0, 6),
      } : null;
      const analysis = rxState.get('resume_analysis');
      const jdMatch = rxState.get('jd_match');
      const skillGap = rxState.get('skill_gap');
      return {
        page: path,
        preferred_role: rxSettings.get().preferred_role || '',
        resume: safeResume,
        ats_estimate: analysis ? analysis.ats_readability : null,
        latest_jd_match: jdMatch ? { score: jdMatch.match_percentage, missing_skills: jdMatch.missing_skills } : null,
        latest_skill_gap: skillGap ? { role: skillGap.job_title, match: skillGap.overall_match, missing: (skillGap.missing || []).slice(0, 6) } : null,
      };
    }

    function togglePanel(forceOpen) {
      const open = typeof forceOpen === 'boolean' ? forceOpen : !panel.classList.contains('open');
      panel.classList.toggle('open', open);
      fab.setAttribute('aria-expanded', open ? 'true' : 'false');
      if (open) {
        renderMessages();
        renderPrompts();
        setTimeout(() => input.focus(), 60);
      }
    }

    fab.addEventListener('click', () => togglePanel());
    closeBtn.addEventListener('click', () => togglePanel(false));
    clearBtn.addEventListener('click', () => {
      saveHistory([]);
      renderMessages();
    });

    async function sendMessage(text) {
      const msg = (text || '').trim();
      if (!msg || sending) return;
      sending = true;
      sendBtn.disabled = true;
      input.value = '';

      const hist = getHistory();
      hist.push({ role: 'user', content: msg });
      saveHistory(hist);
      renderMessages();

      const typing = document.createElement('div');
      typing.className = 'rumi-msg assistant';
      typing.textContent = langSel.value === 'hi' ? 'Rumi सोच रही है...' : 'Rumi is thinking...';
      msgBox.appendChild(typing);
      msgBox.scrollTop = msgBox.scrollHeight;

      try {
        const res = await apiFetch('/api/rumi/chat', {
          method: 'POST',
          body: JSON.stringify({
            message: msg,
            portal: portal,
            history: hist.slice(-8),
            context: buildSafeContext(),
            ai_prefs: rxSettings.aiPrefs(langSel.value),
          }),
        });
        typing.remove();
        hist.push({ role: 'assistant', content: res.reply || 'I could not form a response right now.' });
        saveHistory(hist);
        renderMessages();
      } catch (e) {
        typing.remove();
        hist.push({ role: 'assistant', content: 'Sorry, I ran into an issue reaching the AI service: ' + (e.message || 'Please try again.') });
        saveHistory(hist);
        renderMessages();
      } finally {
        sending = false;
        sendBtn.disabled = false;
      }
    }

    form.addEventListener('submit', (e) => {
      e.preventDefault();
      sendMessage(input.value);
    });

    window.askRumi = function (promptText) {
      togglePanel(true);
      if (promptText) sendMessage(promptText);
    };
  });
})();
