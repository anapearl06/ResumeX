// ============================================================
// ResumeX Core Client Engine
// 6 Natural Themes × Light/Dark/System · Desk Backdrop · EN / हिन्दी / Bilingual i18n · State
// ============================================================

const RX_THEMES = [
  { id: 'warm-paper', label: 'Warm Paper', lightDot: '#B8421A', lightBg: '#F5F0E6', darkDot: '#E0724B', darkBg: '#171412', desc: 'Ivory cotton sheet & terracotta ink' },
  { id: 'sandstone', label: 'Linen & Oak', lightDot: '#8C4E27', lightBg: '#F1EADF', darkDot: '#D49A6A', darkBg: '#16130F', desc: 'Natural woven linen & warm oak' },
  { id: 'matcha-sage', label: 'Botanical Sage', lightDot: '#216144', lightBg: '#ECF1E9', darkDot: '#57B887', darkBg: '#101813', desc: 'Soft eucalyptus cream & forest green' },
  { id: 'cobalt-studio', label: 'Oxford Ink', lightDot: '#1E40AF', lightBg: '#EDF1F7', darkDot: '#60A5FA', darkBg: '#0D1320', desc: 'Archival white & fountain-pen blue' },
  { id: 'rosewood', label: 'Mulberry Press', lightDot: '#A11F58', lightBg: '#F6ECEF', darkDot: '#E46F9F', darkBg: '#181014', desc: 'Warm parchment & muted burgundy' },
  { id: 'midnight-espresso', label: 'Espresso Study', lightDot: '#8C4A19', lightBg: '#F3ECE4', darkDot: '#E5A23C', darkBg: '#100D0B', desc: 'Roasted walnut & warm brass' },
];

const THEME_STORAGE_KEY = 'resumex_theme';
const MODE_STORAGE_KEY = 'resumex_mode';
const BACKDROP_STORAGE_KEY = 'resumex_backdrop';
const SETTINGS_STORAGE_KEY = 'resumex_settings';

const DEFAULT_SETTINGS = {
  ui_lang: 'en',
  ai_lang: 'en',
  ai_style: 'concise',
  ai_tone: 'simple',
  rumi_suggestions: true,
  notif_toasts: true,
  notif_assessment_banner: true,
  preferred_role: '',
  recruiter_org: '',
  default_portal: 'candidate',
};

const rxSettings = {
  get() {
    try {
      const raw = localStorage.getItem(SETTINGS_STORAGE_KEY);
      if (raw) return { ...DEFAULT_SETTINGS, ...JSON.parse(raw) };
    } catch (e) {}
    return { ...DEFAULT_SETTINGS };
  },
  update(partial) {
    const next = { ...this.get(), ...partial };
    try {
      localStorage.setItem(SETTINGS_STORAGE_KEY, JSON.stringify(next));
    } catch (e) {}
    applyTranslations();
    syncQuickLangBars();
    document.dispatchEvent(new CustomEvent('rx:settings-changed', { detail: next }));
    return next;
  },
  aiPrefs(overrideLang) {
    const s = this.get();
    return {
      language: overrideLang || s.ai_lang || s.ui_lang || 'en',
      style: s.ai_style || 'concise',
      tone: s.ai_tone || 'simple',
    };
  },
};

function getStoredTheme() {
  try {
    const saved = localStorage.getItem(THEME_STORAGE_KEY);
    if (saved && RX_THEMES.some(t => t.id === saved)) return saved;
  } catch (e) {}
  return 'warm-paper';
}

function getStoredMode() {
  try {
    const saved = localStorage.getItem(MODE_STORAGE_KEY);
    if (saved === 'light' || saved === 'dark' || saved === 'system') return saved;
  } catch (e) {}
  return getStoredTheme() === 'midnight-espresso' ? 'dark' : 'light';
}

function getStoredBackdrop() {
  try {
    const saved = localStorage.getItem(BACKDROP_STORAGE_KEY);
    if (saved === 'photo' || saved === 'minimal') return saved;
  } catch (e) {}
  return 'photo';
}

function resolveEffectiveMode(mode) {
  if (mode === 'system') {
    return (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) ? 'dark' : 'light';
  }
  return mode === 'dark' ? 'dark' : 'light';
}

function applyAppearance(themeId, modeVal, backdropVal) {
  const validTheme = RX_THEMES.find(t => t.id === (themeId || getStoredTheme())) || RX_THEMES[0];
  const mode = modeVal || getStoredMode();
  const backdrop = backdropVal || getStoredBackdrop();
  const effective = resolveEffectiveMode(mode);

  document.documentElement.setAttribute('data-theme', validTheme.id);
  document.documentElement.setAttribute('data-mode', effective);
  document.documentElement.setAttribute('data-mode-pref', mode);
  document.documentElement.setAttribute('data-backdrop', backdrop);

  try {
    localStorage.setItem(THEME_STORAGE_KEY, validTheme.id);
    localStorage.setItem(MODE_STORAGE_KEY, mode);
    localStorage.setItem(BACKDROP_STORAGE_KEY, backdrop);
  } catch (e) {}

  document.querySelectorAll('.theme-option[data-theme-id]').forEach(btn => {
    const isAct = btn.dataset.themeId === validTheme.id;
    btn.classList.toggle('active', isAct);
    const chk = btn.querySelector('.theme-check');
    if (chk) chk.style.opacity = isAct ? '1' : '0';
  });
  document.querySelectorAll('.mode-seg-btn[data-mode-val]').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.modeVal === mode);
  });
  document.querySelectorAll('.backdrop-seg-btn[data-backdrop-val]').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.backdropVal === backdrop);
  });
  document.querySelectorAll('.theme-active-name').forEach(el => {
    el.textContent = validTheme.label;
  });
  document.dispatchEvent(new CustomEvent('rx:appearance-changed', { detail: { theme: validTheme.id, mode, effective, backdrop } }));
}

function applyTheme(themeId) {
  applyAppearance(themeId, getStoredMode(), getStoredBackdrop());
}

function applyMode(modeVal) {
  applyAppearance(getStoredTheme(), modeVal, getStoredBackdrop());
}

function applyBackdrop(backdropVal) {
  applyAppearance(getStoredTheme(), getStoredMode(), backdropVal);
}

// Immediate apply before paint settles
applyAppearance(getStoredTheme(), getStoredMode(), getStoredBackdrop());

if (window.matchMedia) {
  const mq = window.matchMedia('(prefers-color-scheme: dark)');
  const onSysChange = () => {
    if (getStoredMode() === 'system') applyAppearance(getStoredTheme(), 'system', getStoredBackdrop());
  };
  if (mq.addEventListener) mq.addEventListener('change', onSysChange);
}

function renderThemePickers() {
  const current = getStoredTheme();
  const currentMode = getStoredMode();
  const currentBackdrop = getStoredBackdrop();
  const effective = resolveEffectiveMode(currentMode);
  const currentObj = RX_THEMES.find(t => t.id === current) || RX_THEMES[0];
  const isHr = window.location.pathname.startsWith('/hr');
  const settingsUrl = isHr ? '/hr/settings' : '/candidate/settings';

  document.querySelectorAll('[data-theme-picker]').forEach(container => {
    const direction = container.dataset.direction === 'down' ? 'down' : 'up';
    container.className = 'theme-menu-wrap';
    container.innerHTML = `
      <button type="button" class="theme-trigger" aria-haspopup="true" aria-expanded="false" title="Theme & appearance">
        <span class="theme-trigger-dot"></span>
        <span class="theme-active-name">${currentObj.label}</span>
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="opacity:.65"><polyline points="6 9 12 15 18 9"/></svg>
      </button>
      <div class="theme-popover ${direction}" role="menu">
        <div class="theme-popover-head">Appearance</div>
        <div class="mode-segmented">
          <button type="button" class="mode-seg-btn ${currentMode === 'light' ? 'active' : ''}" data-mode-val="light">Light</button>
          <button type="button" class="mode-seg-btn ${currentMode === 'dark' ? 'active' : ''}" data-mode-val="dark">Dark</button>
          <button type="button" class="mode-seg-btn ${currentMode === 'system' ? 'active' : ''}" data-mode-val="system">Auto</button>
        </div>
        <div class="theme-popover-head">Backdrop</div>
        <div class="mode-segmented" style="grid-template-columns:1fr 1fr;">
          <button type="button" class="mode-seg-btn backdrop-seg-btn ${currentBackdrop === 'photo' ? 'active' : ''}" data-backdrop-val="photo">Desk Photo</button>
          <button type="button" class="mode-seg-btn backdrop-seg-btn ${currentBackdrop === 'minimal' ? 'active' : ''}" data-backdrop-val="minimal">Plain Paper</button>
        </div>
        <div class="theme-popover-head">Theme</div>
        ${RX_THEMES.map(theme => {
          const isAct = theme.id === current;
          const dot = effective === 'dark' ? theme.darkDot : theme.lightDot;
          const bg = effective === 'dark' ? theme.darkBg : theme.lightBg;
          return `
            <button type="button" class="theme-option ${isAct ? 'active' : ''}" data-theme-id="${theme.id}" role="menuitem">
              <span class="theme-option-left">
                <span class="theme-option-dot" style="background:linear-gradient(135deg, ${dot} 52%, ${bg} 52%)"></span>
                <span>${theme.label}</span>
              </span>
              <svg class="theme-check" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" style="opacity:${isAct ? '1' : '0'}"><polyline points="20 6 9 17 4 12"/></svg>
            </button>`;
        }).join('')}
        <div style="border-top:1px solid var(--border-subtle);margin-top:6px;padding-top:6px;">
          <a href="${settingsUrl}" class="theme-option" style="font-size:11px;color:var(--text-muted);">
            <span>Settings &amp; Language &rarr;</span>
          </a>
        </div>
      </div>
    `;

    const trigger = container.querySelector('.theme-trigger');
    const popover = container.querySelector('.theme-popover');

    trigger.addEventListener('click', (e) => {
      e.stopPropagation();
      const willOpen = !popover.classList.contains('open');
      document.querySelectorAll('.theme-popover.open').forEach(p => p.classList.remove('open'));
      if (willOpen) {
        popover.classList.add('open');
        trigger.setAttribute('aria-expanded', 'true');
      } else {
        trigger.setAttribute('aria-expanded', 'false');
      }
    });

    container.querySelectorAll('.mode-seg-btn[data-mode-val]').forEach(btn => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        applyMode(btn.dataset.modeVal);
      });
    });

    container.querySelectorAll('.backdrop-seg-btn[data-backdrop-val]').forEach(btn => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        applyBackdrop(btn.dataset.backdropVal);
      });
    });

    container.querySelectorAll('.theme-option[data-theme-id]').forEach(btn => {
      btn.addEventListener('click', () => {
        applyTheme(btn.dataset.themeId);
        popover.classList.remove('open');
        trigger.setAttribute('aria-expanded', 'false');
      });
    });
  });

  document.addEventListener('click', () => {
    document.querySelectorAll('.theme-popover.open').forEach(p => p.classList.remove('open'));
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      document.querySelectorAll('.theme-popover.open').forEach(p => p.classList.remove('open'));
    }
  });
}

// ===== TRILINGUAL / BILINGUAL INTERFACE TRANSLATIONS (EN / HI / BILINGUAL) =====
const RX_I18N = {
  en: {
    'nav.candidate': 'Candidate',
    'nav.recruiter': 'Recruiter',
    'nav.dashboard': 'Dashboard',
    'nav.resume_analysis': 'Resume Analysis',
    'nav.upload': 'Upload Resume',
    'nav.jobs': 'Role Matches',
    'nav.skills': 'Skill Gap Analyzer',
    'nav.assessment': 'Self Assessment',
    'nav.interview': 'Interview Prep',
    'nav.jd_matcher': 'JD Matcher',
    'nav.progress': 'Progress & Reports',
    'nav.settings': 'Settings',
    'nav.hr_jobs': 'Job Management',
    'nav.hr_candidates': 'Candidate Pool',
    'nav.hr_shortlist': 'AI Shortlisting',
    'nav.hr_compare': 'Candidate Comparison',
    'nav.hr_analytics': 'Hiring Analytics',
    'nav.hr_reports': 'Hiring Reports',
    'nav.home': 'Home',
    'sec.overview': 'Overview',
    'sec.tools': 'Career Tools',
    'sec.readiness': 'Readiness',
    'sec.account': 'Preferences',
    'sec.recruiting': 'Recruiting',
    'sec.insights': 'Insights',
    'rumi.button': 'Ask Rumi',
    'rumi.tagline': 'Your AI Career Companion',
  },
  hi: {
    'nav.candidate': 'कैंडिडेट',
    'nav.recruiter': 'रिक्रूटर',
    'nav.dashboard': 'डैशबोर्ड',
    'nav.resume_analysis': 'रिज्यूमे विश्लेषण',
    'nav.upload': 'रिज्यूमे अपलोड',
    'nav.jobs': 'उपयुक्त जॉब रोल',
    'nav.skills': 'स्किल गैप विश्लेषण',
    'nav.assessment': 'स्व-मूल्यांकन (टेस्ट)',
    'nav.interview': 'इंटरव्यू तैयारी',
    'nav.jd_matcher': 'JD मिलान (मैचर)',
    'nav.progress': 'प्रगति व रिपोर्ट',
    'nav.settings': 'सेटिंग्स',
    'nav.hr_jobs': 'जॉब प्रबंधन',
    'nav.hr_candidates': 'उम्मीदवार पूल',
    'nav.hr_shortlist': 'AI शॉर्टलिस्टिंग',
    'nav.hr_compare': 'उम्मीदवार तुलना',
    'nav.hr_analytics': 'हायरिंग एनालिटिक्स',
    'nav.hr_reports': 'हायरिंग रिपोर्ट्स',
    'nav.home': 'होम',
    'sec.overview': 'अवलोकन',
    'sec.tools': 'करियर टूल्स',
    'sec.readiness': 'तैयारी व टेस्ट',
    'sec.account': 'प्राथमिकताएँ',
    'sec.recruiting': 'भर्ती प्रबंधन',
    'sec.insights': 'आँकड़े व रिपोर्ट',
    'rumi.button': 'Rumi से पूछें',
    'rumi.tagline': 'आपका AI करियर साथी',
  },
  bilingual: {
    'nav.candidate': 'Candidate · कैंडिडेट',
    'nav.recruiter': 'Recruiter · रिक्रूटर',
    'nav.dashboard': 'Dashboard · डैशबोर्ड',
    'nav.resume_analysis': 'Resume Analysis · विश्लेषण',
    'nav.upload': 'Upload · अपलोड',
    'nav.jobs': 'Role Matches · जॉब मैच',
    'nav.skills': 'Skill Gaps · स्किल गैप',
    'nav.assessment': 'Assessment · टेस्ट',
    'nav.interview': 'Interview · इंटरव्यू',
    'nav.jd_matcher': 'JD Matcher · मिलान',
    'nav.progress': 'Progress · रिपोर्ट',
    'nav.settings': 'Settings · सेटिंग्स',
    'nav.hr_jobs': 'Jobs · जॉब प्रबंधन',
    'nav.hr_candidates': 'Candidates · उम्मीदवार',
    'nav.hr_shortlist': 'Shortlist · शॉर्टलिस्ट',
    'nav.hr_compare': 'Compare · तुलना',
    'nav.hr_analytics': 'Analytics · आँकड़े',
    'nav.hr_reports': 'Reports · रिपोर्ट्स',
    'nav.home': 'Home · होम',
    'sec.overview': 'Overview · अवलोकन',
    'sec.tools': 'Career Tools · टूल्स',
    'sec.readiness': 'Readiness · तैयारी',
    'sec.account': 'Preferences · सेटिंग्स',
    'sec.recruiting': 'Recruiting · भर्ती',
    'sec.insights': 'Insights · विश्लेषण',
    'rumi.button': 'Ask Rumi · पूछें',
    'rumi.tagline': 'AI Career Companion · करियर साथी',
  },
};

// Automatic lossless phrase dictionary for common headings, buttons & labels across pages
const RX_PHRASE_HI = {
  'Welcome back': 'वापसी पर स्वागत है',
  'Upload Your Resume': 'अपना रिज्यूमे अपलोड करें',
  'Upload New Resume': 'नया रिज्यूमे अपलोड करें',
  'Upload Another': 'दूसरा रिज्यूमे अपलोड करें',
  'Upload Resume': 'रिज्यूमे अपलोड करें',
  'Print Report': 'रिपोर्ट प्रिंट करें',
  'Print Summary': 'सारांश प्रिंट करें',
  'Run Deep AI Review': 'विस्तृत AI विश्लेषण चलाएँ',
  'Generate / Refresh Review': 'विश्लेषण बनाएँ / रिफ्रेश करें',
  'Parse & Analyze Resume': 'रिज्यूमे पढ़ें और विश्लेषण करें',
  'Analyze Resume': 'रिज्यूमे का विश्लेषण करें',
  'Extracted Skills': 'रिज्यूमे से निकाले गए कौशल (Skills)',
  'Extracted Experience': 'कार्य / शिक्षण अनुभव (Experience)',
  'Education & Qualifications': 'शिक्षा और योग्यताएँ (Education)',
  'Projects & Initiatives': 'प्रोजेक्ट्स और प्रमुख पहल',
  'Projects': 'प्रोजेक्ट्स / प्रमुख कार्य',
  'Certifications & Credentials': 'प्रमाणपत्र और उपलब्धियाँ',
  'Certifications': 'प्रमाणपत्र (Certifications)',
  'Professional Summary Evaluation': 'प्रोफेशनल सारांश मूल्यांकन',
  'ATS Readability & Completeness': 'ATS पठनीयता और पूर्णता',
  'Categorized Skills Analysis': 'क्षेत्र-अनुसार कौशल वर्गीकरण',
  'Experience Quality & Measurable Outcomes': 'अनुभव गुणवत्ता और परिणाम',
  'Projects Clarity & Recommendations': 'प्रोजेक्ट / कार्य स्पष्टता और सुझाव',
  'Strengths': 'मजबूत पक्ष (Strengths)',
  'Weaknesses & Gaps': 'कमियाँ और सुधार क्षेत्र',
  'Actionable Next Steps': 'अगले व्यावहारिक कदम',
  'Honest Rewrite Suggestions': 'बेहतर लेखन सुझाव (Rewrite)',
  'Profile Strength': 'प्रोफाइल मजबूती',
  'Skills Extracted': 'प्राप्त कौशल',
  'Assessment Avg': 'असेसमेंट औसत',
  'Interview Qs': 'इंटरव्यू प्रश्न',
  'Estimated Role Matches': 'अनुमानित उपयुक्त करियर रोल',
  'Find Matches': 'रोल खोजें',
  'Refresh Matches': 'फिर से खोजें',
  'View All': 'सभी देखें',
  'Job Matcher': 'उपयुक्त करियर व जॉब मैचर',
  'Skill Gaps': 'स्किल गैप विश्लेषण',
  'Analyze Gaps': 'स्किल गैप जाँचें',
  'Role Readiness': 'रोल के लिए तैयारी',
  'Skills Breakdown': 'कौशल विवरण',
  'Skills You Have': 'आपके पास मौजूद कौशल',
  'Skills To Learn': 'सीखने योग्य कौशल',
  'JD Matcher': 'जॉब डिस्क्रिप्शन (JD) मिलान',
  'Paste Job Description': 'जॉब डिस्क्रिप्शन यहाँ पेस्ट करें',
  'Check Compatibility': 'अनुकूलता (Compatibility) जाँचें',
  'Match Overview': 'मिलान अवलोकन',
  'Detailed Breakdown': 'विस्तृत विश्लेषण',
  'Generate Questions': 'प्रश्न तैयार करें',
  'Full Mock Interview': 'पूरा मॉक इंटरव्यू',
  'Self Assessment & Readiness': 'स्व-मूल्यांकन और जॉब तैयारी',
  'New Assessment': 'नया टेस्ट बनाएँ',
  'Configure Assessment': 'असेसमेंट सेटअप करें',
  'Generate & Start Assessment': 'टेस्ट बनाएँ और शुरू करें',
  'Recruiter Dashboard': 'रिक्रूटर डैशबोर्ड',
  'Active Jobs': 'सक्रिय जॉब्स',
  'Candidates': 'उम्मीदवार',
  'Strong Matches': 'मजबूत मिलान',
  'Shortlist': 'AI शॉर्टलिस्ट',
  'Run Shortlist': 'शॉर्टलिस्ट चलाएँ',
  'Create Job': 'नई जॉब बनाएँ',
  'Save Profile Defaults': 'प्रोफाइल सेटिंग्स सेव करें',
  'Appearance & Themes': 'दिखावट और थीम्स (Themes)',
  'Interface Language': 'वेबसाइट और रिपोर्ट की भाषा',
};

function t(key, fallback) {
  const lang = rxSettings.get().ui_lang || 'en';
  const dict = RX_I18N[lang] || RX_I18N.en;
  return dict[key] || RX_I18N.en[key] || fallback || key;
}

function applyTranslations() {
  const lang = rxSettings.get().ui_lang || 'en';
  document.documentElement.lang = lang === 'hi' ? 'hi' : 'en';

  document.querySelectorAll('[data-i18n]').forEach(el => {
    const key = el.getAttribute('data-i18n');
    const text = t(key, el.textContent);
    if (text) el.textContent = text;
  });

  // Translate leaf headings, labels, card titles & buttons losslessly
  const selectors = 'h1:not([data-i18n]), .card-title:not([data-i18n]), .stat-label:not([data-i18n]), button.btn:not([data-i18n]):not(.lang-pill-btn):not(.mode-seg-btn):not(.theme-trigger), a.btn:not([data-i18n])';
  document.querySelectorAll(selectors).forEach(el => {
    if (el.children.length > 0) return; // Only translate pure text leaf nodes so icons/badges stay untouched
    if (!el.dataset.origText) {
      el.dataset.origText = el.textContent.trim();
    }
    const orig = el.dataset.origText;
    const hi = RX_PHRASE_HI[orig];
    if (!hi) return;
    if (lang === 'hi') {
      el.textContent = hi;
    } else if (lang === 'bilingual') {
      // Keep buttons compact in bilingual mode, expand section/page titles
      if (el.matches('h1, .card-title')) {
        el.textContent = `${orig} · ${hi}`;
      } else {
        el.textContent = orig;
      }
    } else {
      el.textContent = orig;
    }
  });
}

// ===== GLOBAL QUICK LANGUAGE SWITCHER (EN | हिन्दी | EN+हिं) =====
function setGlobalLanguage(langMode) {
  const valid = ['en', 'hi', 'bilingual'].includes(langMode) ? langMode : 'en';
  rxSettings.update({ ui_lang: valid, ai_lang: valid });
  const msg = valid === 'hi'
    ? 'भाषा हिन्दी में सेट की गई'
    : valid === 'bilingual'
      ? 'Bilingual (English + हिन्दी) mode enabled'
      : 'Language set to English';
  toast(msg, 'success');
}

function syncQuickLangBars() {
  const cur = rxSettings.get().ui_lang || 'en';
  document.querySelectorAll('[data-lang-switcher]').forEach(wrap => {
    wrap.querySelectorAll('.lang-pill-btn').forEach(btn => {
      btn.classList.toggle('active', btn.dataset.langVal === cur);
    });
  });
}

function mountQuickLanguageSwitchers() {
  // Attach to any explicit [data-lang-switcher] containers OR auto-insert into .topbar-actions / .lp-nav-actions
  let host = document.querySelector('.lp-nav-actions') || document.querySelector('.topbar-actions');
  if (!host) {
    const topbar = document.querySelector('.topbar');
    if (topbar) {
      host = document.createElement('div');
      host.className = 'topbar-actions';
      topbar.appendChild(host);
    }
  }
  if (host && !host.querySelector('[data-lang-switcher]')) {
    const bar = document.createElement('div');
    bar.setAttribute('data-lang-switcher', '1');
    bar.className = 'lang-switch-bar no-print';
    bar.setAttribute('role', 'group');
    bar.setAttribute('aria-label', 'Language switcher');
    host.insertBefore(bar, host.firstChild);
  }

  document.querySelectorAll('[data-lang-switcher]').forEach(bar => {
    bar.classList.add('lang-switch-bar');
    const cur = rxSettings.get().ui_lang || 'en';
    bar.innerHTML = `
      <button type="button" class="lang-pill-btn ${cur === 'en' ? 'active' : ''}" data-lang-val="en" title="English">EN</button>
      <button type="button" class="lang-pill-btn ${cur === 'hi' ? 'active' : ''}" data-lang-val="hi" title="हिन्दी (Hindi)">हिन्दी</button>
      <button type="button" class="lang-pill-btn ${cur === 'bilingual' ? 'active' : ''}" data-lang-val="bilingual" title="Bilingual (English + हिन्दी)">EN+हिं</button>
    `;
    bar.querySelectorAll('.lang-pill-btn').forEach(btn => {
      btn.addEventListener('click', () => setGlobalLanguage(btn.dataset.langVal));
    });
  });
}

// ===== ON-DEMAND REPORT TRANSLATION HELPER =====
async function translateReportPayload(cacheKeyBase, payload, targetLang) {
  if (!payload) return null;
  const cacheKey = `${cacheKeyBase}_lang_${targetLang}`;
  const cached = rxState.get(cacheKey);
  if (cached) return cached;

  const res = await apiFetch('/api/translate-content', {
    method: 'POST',
    body: JSON.stringify({ target_lang: targetLang, payload }),
  });
  if (res && res.translated) {
    rxState.set(cacheKey, res.translated);
    return res.translated;
  }
  return payload;
}

// ===== CLIENT CACHE / SERVERLESS STATE SYNC =====
const rxState = {
  get(key, fallback = null) {
    try {
      const raw = localStorage.getItem('rx_' + key);
      return raw ? JSON.parse(raw) : fallback;
    } catch (e) {
      return fallback;
    }
  },
  set(key, value) {
    try {
      if (value === null || value === undefined) {
        localStorage.removeItem('rx_' + key);
      } else {
        localStorage.setItem('rx_' + key, JSON.stringify(value));
      }
    } catch (e) {}
  },
  clearLanguageVariants(prefix) {
    ['en', 'hi', 'bilingual'].forEach(l => this.set(`${prefix}_lang_${l}`, null));
  },
  clearCandidateAnalyses() {
    this.set('resume_analysis', null);
    this.set('job_matches', null);
    this.set('skill_gap', null);
    this.set('interview_prep', null);
    this.set('jd_match', null);
    this.clearLanguageVariants('resume_analysis');
    this.clearLanguageVariants('resume_view');
    this.clearLanguageVariants('jd_match');
    this.clearLanguageVariants('skill_gap');
  },
  clearAllCandidate() {
    this.set('resume', null);
    this.set('assessment_history', null);
    this.set('assessment_profs', null);
    this.set('assessment_readiness', null);
    this.clearCandidateAnalyses();
  },
  clearAllHR() {
    this.set('hr_jobs', null);
    this.set('hr_candidates', null);
    this.set('hr_matches', null);
  },
};

// ===== TOAST =====
function toast(message, type = '') {
  if (type !== 'error' && rxSettings.get().notif_toasts === false) return;
  const el = document.createElement('div');
  el.className = 'toast ' + type;
  el.setAttribute('role', 'status');

  const icons = {
    success: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:15px;height:15px;flex-shrink:0"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><path d="m9 11 3 3L22 4"/></svg>',
    error: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:15px;height:15px;flex-shrink:0"><circle cx="12" cy="12" r="10"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/></svg>',
    default: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:15px;height:15px;flex-shrink:0"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>',
  };

  el.innerHTML = icons[type] || icons.default;
  el.appendChild(document.createTextNode(' '));
  el.appendChild(document.createTextNode(message));
  document.body.appendChild(el);

  setTimeout(() => {
    el.style.opacity = '0';
    setTimeout(() => el.remove(), 220);
  }, 3000);
}

// ===== FETCH HELPER =====
async function apiFetch(url, options = {}) {
  const isFormData = options.body instanceof FormData;
  const headers = isFormData ? (options.headers || {}) : { 'Content-Type': 'application/json', ...(options.headers || {}) };
  const res = await fetch(url, { ...options, headers });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || 'Something went wrong');
  return data;
}

// ===== ESCAPE HTML =====
function esc(str) {
  if (str === null || str === undefined) return '';
  const d = document.createElement('div');
  d.textContent = String(str);
  return d.innerHTML;
}

// ===== MATCH RING (RESPONSIVE) =====
function matchRing(id, score, color) {
  color = color || 'var(--primary)';
  const el = document.getElementById(id);
  if (!el) return;
  const numeric = Math.max(0, Math.min(100, Number(score) || 0));
  const r = 30;
  const c = 2 * Math.PI * r;
  const offset = c - (numeric / 100) * c;
  el.innerHTML =
    '<svg viewBox="0 0 72 72">' +
    '<circle class="ring-bg" cx="36" cy="36" r="' + r + '"/>' +
    '<circle class="ring-fill" cx="36" cy="36" r="' + r + '" stroke="' + color + '" stroke-dasharray="' + c + '" stroke-dashoffset="' + c + '"/>' +
    '</svg>' +
    '<div class="ring-text">' + numeric + '%</div>';
  requestAnimationFrame(function () {
    requestAnimationFrame(function () {
      const fill = el.querySelector('.ring-fill');
      if (fill) fill.style.strokeDashoffset = offset;
    });
  });
}

// ===== DOWNLOAD HELPER (REAL EXPORTS) =====
function downloadTextFile(filename, content, mimeType = 'text/plain;charset=utf-8') {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// ===== INIT MOBILE SIDEBAR, THEME PICKERS, QUICK LANG SWITCHERS & I18N =====
document.addEventListener('DOMContentLoaded', function () {
  mountQuickLanguageSwitchers();
  renderThemePickers();
  applyTranslations();

  const sidebar = document.querySelector('.sidebar');
  if (!sidebar) return;

  const btn = document.createElement('button');
  btn.className = 'mobile-nav-toggle';
  btn.setAttribute('aria-label', 'Toggle navigation');
  btn.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" style="width:18px;height:18px"><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/></svg>';
  document.body.appendChild(btn);

  const overlay = document.createElement('div');
  overlay.className = 'sidebar-overlay';
  document.body.appendChild(overlay);

  function open() {
    sidebar.classList.add('open');
    overlay.classList.add('active');
    btn.classList.add('active');
  }
  function close() {
    sidebar.classList.remove('open');
    overlay.classList.remove('active');
    btn.classList.remove('active');
  }
  btn.addEventListener('click', function () {
    sidebar.classList.contains('open') ? close() : open();
  });
  overlay.addEventListener('click', close);
});
