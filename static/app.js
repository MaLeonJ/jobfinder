// Lógica del frontend de JobFinder (render progresivo, delegación de eventos y acordeón en sitio)

const PAGE_SIZE = 60;

const state = {
  view: "search",
  meta: null,
  enableCv: false,
  sources: [],
  selectedSources: new Set(),
  jobs: [],
  jobsById: new Map(),
  visibleLimit: PAGE_SIZE,
  trackerJobs: [],
  trackerById: new Map(),
  trackerLimit: PAGE_SIZE,
  expandedIds: new Set(),
  trackerFilter: "Guardada",
  pendingConfirm: null,
  pollTimer: null,
  queryAbort: null,
  filters: {
    time_window: "48h",
    modalities: [],
    work_modes: [],
    language: "Ambos",
    regions: [],
    countries: [],
    us_subregions: [],
    include_tags: [],
    exclusive_tags: false,
    exclude_tags: [],
    query_text: "",
    hide_discarded: true,
    only_selected_sources: false,
    hide_low_confidence: false,
  },
};

const $ = (id) => document.getElementById(id);

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function todayLocalISO() {
  const d = new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

// Convierte fechas UTC con hora real a fecha local del usuario (evita mostrar "mañana" tras las 8 PM);
// si la fuente solo dio el día (T00:00:00Z), conserva ese día exacto.
function formatJobDate(isoStr) {
  if (!isoStr) return "Sin fecha";
  if (isoStr.endsWith("T00:00:00Z") || isoStr.length === 10) {
    return isoStr.slice(0, 10);
  }
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return isoStr.slice(0, 10);
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

let toastTimer = null;
function showToast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.add("visible");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("visible"), 3400);
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  if (!res.ok) {
    let detail = `Error HTTP ${res.status}`;
    try {
      const data = await res.json();
      if (data.detail) detail = data.detail;
    } catch (_) {}
    throw new Error(detail);
  }
  return res.json();
}

// Modo claro / oscuro fluido (View Transitions API acelerado por GPU)
const ICON_MOON = `<svg viewBox="0 0 24 24"><path d="M21 12.79A9 9 0 1 1 11.21 3a7 7 0 0 0 9.79 9.79z"/></svg>`;
const ICON_SUN = `<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M4.93 4.93l1.41 1.41m11.32 11.32 1.41 1.41M2 12h2m16 0h2M4.93 19.07l1.41-1.41m11.32-11.32 1.41-1.41"/></svg>`;

function setThemeDOM(theme) {
  const isDark = theme === "dark";
  document.documentElement.setAttribute("data-theme", isDark ? "dark" : "light");
  const metaTheme = document.querySelector('meta[name="theme-color"]');
  if (metaTheme) metaTheme.setAttribute("content", isDark ? "#121418" : "#f4f5f7");
  $("btn-theme-toggle").innerHTML = isDark ? `${ICON_SUN}<span>Claro</span>` : `${ICON_MOON}<span>Oscuro</span>`;
  try {
    localStorage.setItem("jobfinder_theme", isDark ? "dark" : "light");
  } catch (_) {}
}

function applyTheme(theme, animate = false) {
  if (!animate) {
    setThemeDOM(theme);
    return;
  }
  if (typeof document.startViewTransition === "function") {
    document.startViewTransition(() => setThemeDOM(theme));
  } else {
    document.documentElement.classList.add("theme-fallback-anim");
    setThemeDOM(theme);
    setTimeout(() => document.documentElement.classList.remove("theme-fallback-anim"), 260);
  }
}

function initTheme() {
  // Arranca siempre en modo oscuro al abrir la aplicación (se puede cambiar a claro en cualquier momento)
  applyTheme("dark", false);
}

// Cambio de pestañas (Buscador / Fuentes / Tracker)
function setView(viewName) {
  state.view = viewName;
  document.querySelectorAll(".nav-tab").forEach((b) => {
    b.classList.toggle("active", b.dataset.view === viewName);
  });
  document.querySelectorAll(".view-panel").forEach((p) => {
    p.classList.toggle("active", p.id === `view-${viewName}`);
  });
  if (viewName === "tracker") {
    loadTrackerJobs();
  }
}

// Fuentes y estado de disponibilidad
async function loadSources(initDefaultSelection = false) {
  const data = await api("/api/sources");
  state.sources = data.sources || [];

  if (initDefaultSelection) {
    state.selectedSources.clear();
    // Por defecto marco todas las fuentes disponibles excepto Jobsora España y Chiletrabajos
    const excludedByDefault = new Set(["jobsora_es", "chiletrabajos"]);
    state.sources.forEach((s) => {
      if (s.healthy && !excludedByDefault.has(s.id)) {
        state.selectedSources.add(s.id);
      }
    });
  } else {
    state.sources.forEach((s) => {
      if (!s.healthy) {
        state.selectedSources.delete(s.id);
      }
    });
  }

  renderSources();
}

function renderSources() {
  const container = $("sources-container");
  const groups = {};
  state.sources.forEach((s) => {
    if (!groups[s.category]) groups[s.category] = [];
    groups[s.category].push(s);
  });

  const healthyCount = state.sources.filter((s) => s.healthy).length;
  const errCount = state.sources.length - healthyCount;
  const selCount = Array.from(state.selectedSources).filter((id) => {
    const src = state.sources.find((x) => x.id === id);
    return src && src.healthy;
  }).length;

  $("badge-sources").textContent = `${selCount}/${healthyCount}`;
  $("sidebar-sources-text").textContent = `${selCount} fuentes activas`;
  $("sources-summary-count").textContent =
    `${selCount} marcadas · ${healthyCount} activas` +
    (errCount > 0 ? ` · ${errCount} sin respuesta` : "");

  container.innerHTML = Object.entries(groups)
    .map(([cat, list]) => {
      const catHealthy = list.filter((x) => x.healthy).length;
      const cards = list
        .map((s) => {
          const disabled = !s.healthy;
          const checked = !disabled && state.selectedSources.has(s.id);
          let statusHtml = `<span class="source-status-tag unverified">Sin verificar</span>`;
          if (s.checked) {
            if (s.healthy) {
              const lat = s.latency_ms != null ? ` ${s.latency_ms}ms` : "";
              statusHtml = `<span class="source-status-tag ok">OK${lat}</span>`;
            } else {
              statusHtml = `<span class="source-status-tag err" title="${escapeHtml(s.error)}">Error: ${escapeHtml(s.error || "No responde")}</span>`;
            }
          }
          return `
            <label class="source-card ${disabled ? "disabled" : ""}" title="${disabled ? escapeHtml("Fuente deshabilitada: " + (s.error || "No responde")) : escapeHtml(s.description)}">
              <input
                type="checkbox"
                data-source-id="${escapeHtml(s.id)}"
                ${checked ? "checked" : ""}
                ${disabled ? "disabled" : ""}
              />
              <div class="source-info">
                <div class="source-top">
                  <span class="source-name">${escapeHtml(s.name)}</span>
                  ${statusHtml}
                </div>
                <div class="source-desc">${escapeHtml(s.description)}</div>
                <div class="source-meta">Regiones: ${escapeHtml((s.regions || []).join(", "))}</div>
              </div>
            </label>
          `;
        })
        .join("");
      return `
        <div class="source-category">
          <div class="source-cat-header">
            <span>${escapeHtml(cat)}</span>
            <span class="source-cat-count">${catHealthy}/${list.length} activas</span>
          </div>
          <div class="source-grid">${cards}</div>
        </div>
      `;
    })
    .join("");
}

async function runHealthCheck() {
  const btn = $("btn-check-health");
  btn.disabled = true;
  btn.textContent = "Comprobando…";
  try {
    const res = await api("/api/sources/check", { method: "POST", body: JSON.stringify({}) });
    state.sources = res.sources || [];
    state.sources.forEach((s) => {
      if (!s.healthy) state.selectedSources.delete(s.id);
    });
    renderSources();
    showToast(
      `Fuentes comprobadas: ${res.healthy_count} activas, ${res.unhealthy_count} sin respuesta.`
    );
  } catch (e) {
    showToast(`Error comprobando fuentes: ${e.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = "Comprobar fuentes";
  }
}

// Filtros y etiquetas dinámicas
function buildFilterPayload(overrideStatuses = null) {
  const f = state.filters;
  let statuses = overrideStatuses || [];
  if (!overrideStatuses && f.hide_discarded) {
    statuses = ["Nueva", "Guardada", "Postulada", "Seguimiento"];
  }
  const sources = f.only_selected_sources ? Array.from(state.selectedSources) : [];
  return {
    time_window: f.time_window,
    modalities: f.modalities,
    work_modes: f.work_modes,
    language: f.language,
    regions: f.regions,
    countries: f.countries,
    us_subregions: f.countries.includes("Estados Unidos") ? f.us_subregions : [],
    include_tags: f.include_tags,
    exclusive_tags: f.exclusive_tags,
    exclude_tags: f.exclude_tags,
    sources,
    statuses,
    query_text: f.query_text,
    hide_low_confidence: Boolean(f.hide_low_confidence),
    limit: 5000,
  };
}

function renderTagChips() {
  const inc = state.filters.include_tags;
  const exc = state.filters.exclude_tags;
  $("btn-clear-tags").style.display = inc.length > 0 ? "inline" : "none";

  $("include-chips").innerHTML = inc
    .map(
      (t, idx) =>
        `<span class="chip">${escapeHtml(t)} <button data-rm-inc="${idx}" title="Quitar">&times;</button></span>`
    )
    .join("");

  $("exclude-chips").innerHTML = exc
    .map(
      (t, idx) =>
        `<span class="chip chip-exclude">-${escapeHtml(t)} <button data-rm-exc="${idx}" title="Quitar">&times;</button></span>`
    )
    .join("");

  const hint = $("exclusive-hint");
  if (inc.length >= 2) {
    hint.style.display = "block";
    hint.textContent = state.filters.exclusive_tags
      ? `Debe incluir: ${inc.join(" + ")}`
      : `Cualquiera de: ${inc.join(" o ")}`;
  } else {
    hint.style.display = "none";
    hint.textContent = "";
  }
}

function addIncludeTag() {
  const inp = $("input-include-tag");
  const raw = inp.value.trim();
  if (!raw) return;
  raw.split(",").forEach((part) => {
    const clean = part.trim();
    if (clean && !state.filters.include_tags.some((x) => x.toLowerCase() === clean.toLowerCase())) {
      state.filters.include_tags.push(clean);
    }
  });
  inp.value = "";
  renderTagChips();
  queryJobs();
}

function addExcludeTag() {
  const inp = $("input-exclude-tag");
  const raw = inp.value.trim();
  if (!raw) return;
  raw.split(",").forEach((part) => {
    const clean = part.trim();
    if (clean && !state.filters.exclude_tags.some((x) => x.toLowerCase() === clean.toLowerCase())) {
      state.filters.exclude_tags.push(clean);
    }
  });
  inp.value = "";
  renderTagChips();
  queryJobs();
}

function syncFilterUI() {
  const f = state.filters;
  $("seg-time").querySelectorAll(".seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.val === f.time_window));
  $("seg-language").querySelectorAll(".seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.val === f.language));
  $("pills-modality").querySelectorAll(".toggle-pill").forEach((b) => b.classList.toggle("active", f.modalities.includes(b.dataset.val)));
  $("pills-work-mode").querySelectorAll(".toggle-pill").forEach((b) => b.classList.toggle("active", f.work_modes.includes(b.dataset.val)));
  $("pills-region").querySelectorAll(".toggle-pill").forEach((b) => b.classList.toggle("active", f.regions.includes(b.dataset.val)));
  $("pills-country").querySelectorAll(".toggle-pill").forEach((b) => b.classList.toggle("active", f.countries.includes(b.dataset.val)));
  $("country-count").textContent = String(f.countries.length);

  // Sub-selector de regiones/estados exclusivo para Estados Unidos
  const usActive = f.countries.includes("Estados Unidos");
  if (!usActive && f.us_subregions.length) {
    f.us_subregions = [];
  }
  $("us-subregion-box").style.display = usActive ? "block" : "none";
  $("btn-clear-us-sub").style.display = f.us_subregions.length > 0 ? "inline" : "none";
  $("pills-us-subregion").querySelectorAll(".toggle-pill").forEach((b) =>
    b.classList.toggle("active", f.us_subregions.includes(b.dataset.val))
  );
  $("chk-exclusive-tags").checked = Boolean(f.exclusive_tags);
  $("chk-hide-discarded").checked = Boolean(f.hide_discarded);
  $("chk-only-selected-sources").checked = Boolean(f.only_selected_sources);
  if ($("chk-hide-low-conf")) $("chk-hide-low-conf").checked = Boolean(f.hide_low_confidence);
  $("input-quick-search").value = f.query_text || "";
  renderTagChips();
}

// Consulta con cancelación de peticiones viejas (AbortController) y render progresivo
async function queryJobs() {
  if (state.queryAbort) {
    state.queryAbort.abort();
  }
  state.queryAbort = new AbortController();

  try {
    const payload = buildFilterPayload();
    const data = await api("/api/jobs/query", {
      method: "POST",
      body: JSON.stringify(payload),
      signal: state.queryAbort.signal,
    });
    state.jobs = data.jobs || [];
    state.jobsById = new Map(state.jobs.map((j) => [j.id, j]));
    state.visibleLimit = PAGE_SIZE;
    $("result-count").textContent = `${data.matched.toLocaleString("es")} de ${data.total_in_db.toLocaleString("es")}`;
    $("badge-search").textContent = String(data.matched);
    renderJobsTable($("jobs-container"), state.jobs, state.visibleLimit, false);
    refreshStatsBadges();
  } catch (err) {
    if (err.name !== "AbortError") {
      showToast(err.message);
    }
  }
}

function buildConfidenceBadgesHTML(j) {
  const meta = j.classification_meta || {};
  const contradictions = Array.isArray(meta.contradictions) ? meta.contradictions : [];
  const wmConf = typeof j.work_mode_confidence === "number" ? j.work_mode_confidence : 0.5;
  const modConf = typeof j.modality_confidence === "number" ? j.modality_confidence : 0.5;
  const minConf = Math.min(wmConf, modConf);
  const parts = [];

  if (meta.verified) {
    const srcLbl = meta.layer === "user_feedback" ? "Corregido manualmente" : "Verificado directamente en la oferta";
    parts.push(`<span class="badge badge-verified" title="${escapeHtml(srcLbl)}">Verificado</span>`);
  } else if (contradictions.length > 0) {
    parts.push(
      `<span class="badge badge-danger" title="${escapeHtml(contradictions.join(" · "))}">Revisar</span>`
    );
  } else if (minConf < 0.65) {
    parts.push(
      `<span class="badge badge-warn" title="Poca información en el anuncio (${Math.round(minConf * 100)}%). Abre la oferta o pulsa Verificar.">Sin confirmar</span>`
    );
  }

  if ((j.geo_spam_count || 1) >= 3) {
    parts.push(
      `<span class="badge badge-spam" title="Esta misma empresa publicó este mismo cargo ${j.geo_spam_count} veces">Repetida ×${j.geo_spam_count}</span>`
    );
  }
  return parts.join("");
}

function buildWorkModePillHTML(workMode) {
  const wm = workMode || "Remoto";
  const cls = wm === "Remoto" ? "is-remote" : wm === "Híbrido" ? "is-hybrid" : "is-onsite";
  return `<span class="work-mode-tag ${cls}"><span class="mode-dot" aria-hidden="true"></span>${escapeHtml(wm)}</span>`;
}

function buildExpandRowHTML(j) {
  const dateStr = formatJobDate(j.posted_at);
  const dateDisplay = j.date_estimated ? `vista ${dateStr}` : dateStr;
  const meta = j.classification_meta || {};
  const wmPct = Math.round((typeof j.work_mode_confidence === "number" ? j.work_mode_confidence : 0.5) * 100);
  const modPct = Math.round((typeof j.modality_confidence === "number" ? j.modality_confidence : 0.5) * 100);
  const reasons = Array.isArray(meta.reasons) ? meta.reasons : [];
  const contradictions = Array.isArray(meta.contradictions) ? meta.contradictions : [];

  const alertHtml = contradictions.length
    ? `<div class="expand-alert-banner"><strong>Revisar:</strong> ${escapeHtml(contradictions.join(" · "))}</div>`
    : "";

  const techTagsHtml = (j.tags || []).length
    ? `<div class="tech-tags-row">
        ${(j.tags || []).map((t) => `<span class="badge badge-tech">${escapeHtml(t)}</span>`).join("")}
      </div>`
    : "";

  const hasTrackerMeta = Boolean(j.followup_date || j.notes || (state.enableCv && j.cv_used));
  const trackerInfoHtml = hasTrackerMeta
    ? `<div class="expand-note-box">
        ${j.followup_date ? `<span><strong>Seguimiento:</strong> ${escapeHtml(j.followup_date)}</span>` : ""}
        ${state.enableCv && j.cv_used ? `<span><strong>CV:</strong> ${escapeHtml(j.cv_used)}</span>` : ""}
        ${j.notes ? `<span><strong>Nota:</strong> ${escapeHtml(j.notes)}</span>` : ""}
      </div>`
    : "";

  const diagSummary = contradictions.length
    ? `Corregir etiqueta o ver evidencia (${wmPct}% / ${modPct}%)`
    : "Corregir etiqueta o ver evidencia";

  const evidenceLine = reasons.length
    ? `<div class="cls-reasons-line">Confianza ${wmPct}% modalidad · ${modPct}% horario — ${escapeHtml(reasons.slice(0, 4).join(" · "))}</div>`
    : "";

  return `
    <tr class="job-expand-row" data-expand-for="${escapeHtml(j.id)}">
      <td colspan="4">
        <div class="expand-panel">
          <div class="expand-meta-line">
            <span>${escapeHtml(j.region)}${j.country && j.country !== "Global" ? ` · ${escapeHtml(j.country)}` : ""}</span>
            <span>Idioma: <strong>${escapeHtml(j.language)}</strong></span>
            <span>Fuente: <strong>${escapeHtml(j.source_name)}</strong></span>
            <span>Publicada: <strong>${escapeHtml(dateDisplay)}</strong></span>
            ${j.salary ? `<span>Salario: <strong>${escapeHtml(j.salary)}</strong></span>` : ""}
          </div>
          ${alertHtml}
          ${techTagsHtml}
          <div class="expand-desc">${escapeHtml(j.description || "Esta fuente no incluye la descripción completa en el listado. Usa «Verificar oferta» o «Abrir oferta» para leerla.")}</div>
          ${trackerInfoHtml}
          <div class="expand-actions">
            <div class="expand-actions-left">
              <button class="btn btn-sm" data-action-save="${escapeHtml(j.id)}">Guardar</button>
              <button class="btn btn-ok btn-sm" data-action-apply="${escapeHtml(j.id)}">Postular</button>
              <button class="btn btn-subtle btn-sm" data-action-followup="${escapeHtml(j.id)}">En seguimiento</button>
              <button class="btn btn-danger-soft btn-sm" data-action-discard="${escapeHtml(j.id)}">Descartar</button>
            </div>
            <div class="expand-actions-right">
              <button class="btn btn-ghost btn-sm" data-verify-job="${escapeHtml(j.id)}" title="Abre la página oficial para verificar modalidad y descripción completa">Verificar oferta</button>
              <button class="btn btn-primary btn-sm" data-open-url="${escapeHtml(j.url)}">Abrir oferta</button>
            </div>
          </div>
          <details class="diag-disclosure">
            <summary>${escapeHtml(diagSummary)}</summary>
            <div class="diag-body">
              ${evidenceLine}
              <div class="feedback-strip">
                <button class="feedback-btn" data-fb-job="${escapeHtml(j.id)}" data-fb-field="work_mode" data-fb-val="En sitio">Es Presencial</button>
                <button class="feedback-btn" data-fb-job="${escapeHtml(j.id)}" data-fb-field="work_mode" data-fb-val="Híbrido">Es Híbrido</button>
                <button class="feedback-btn" data-fb-job="${escapeHtml(j.id)}" data-fb-field="work_mode" data-fb-val="Remoto">Es Remoto</button>
                <button class="feedback-btn" data-fb-job="${escapeHtml(j.id)}" data-fb-field="modality" data-fb-val="Full-Time">Es Full-Time</button>
                <button class="feedback-btn" data-fb-job="${escapeHtml(j.id)}" data-fb-field="modality" data-fb-val="Part-Time">Es Part-Time</button>
                <button class="feedback-btn feedback-btn-danger" data-fb-job="${escapeHtml(j.id)}" data-fb-field="spam" data-fb-val="spam">Marcar spam</button>
              </div>
            </div>
          </details>
        </div>
      </td>
    </tr>
  `;
}

function buildMainRowHTML(j, isTrackerView) {
  const isExpanded = state.expandedIds.has(j.id);
  const dateStr = formatJobDate(j.posted_at);
  const dateText = j.date_estimated ? `vista ${dateStr}` : dateStr;
  const subParts = [...(j.modalities || [])];
  if (j.language) subParts.push(j.language);
  const subLine = subParts.join(" · ");

  const inlineTags = (j.tags || []).slice(0, 3);
  const inlineTagsHtml = inlineTags.length
    ? `<div class="job-inline-tags">${inlineTags.map((t) => `<span class="inline-skill">${escapeHtml(t)}</span>`).join("")}</div>`
    : "";

  const thirdCol = isTrackerView
    ? `<td>
        <div class="source-col-name">${j.followup_date ? escapeHtml(j.followup_date) : "Sin fecha"}</div>
        ${state.enableCv && j.cv_used ? `<div class="source-col-date">CV: ${escapeHtml(j.cv_used)}</div>` : ""}
        ${j.notes ? `<div class="source-col-date">${escapeHtml(j.notes.slice(0, 64))}${j.notes.length > 64 ? "…" : ""}</div>` : ""}
      </td>`
    : `<td>
        <div class="source-col-name">${escapeHtml(j.source_name)}</div>
        <div class="source-col-date" ${j.date_estimated ? 'title="El portal no informó fecha; se muestra cuándo se detectó"' : ""}>${escapeHtml(dateText)}</div>
        ${j.salary ? `<div class="source-col-salary">${escapeHtml(j.salary)}</div>` : ""}
      </td>`;

  const statusHtml =
    !isTrackerView && j.status === "Nueva"
      ? `<span class="status-new-muted">—</span>`
      : `<span class="status-pill" data-status="${escapeHtml(j.status)}">${escapeHtml(j.status)}</span>`;

  return `
    <tr class="job-main-row ${isExpanded ? "expanded" : ""}" data-row-id="${escapeHtml(j.id)}">
      <td>
        <div class="job-title-wrap">
          <span class="row-chevron" aria-hidden="true">▸</span>
          <button class="job-title-btn" data-toggle-expand="${escapeHtml(j.id)}" aria-expanded="${isExpanded ? "true" : "false"}">${escapeHtml(j.title)}</button>
        </div>
        <div class="job-company">${escapeHtml(j.company)} · ${escapeHtml(j.location)}</div>
        ${inlineTagsHtml}
      </td>
      <td>
        <div class="mode-cell">
          <div class="mode-primary-row">
            ${buildWorkModePillHTML(j.work_mode)}
            ${buildConfidenceBadgesHTML(j)}
          </div>
          ${subLine ? `<div class="mode-sub-line">${escapeHtml(subLine)}</div>` : ""}
        </div>
      </td>
      ${thirdCol}
      <td class="status-cell">
        ${statusHtml}
      </td>
    </tr>
    ${isExpanded ? buildExpandRowHTML(j) : ""}
  `;
}

function renderJobsTable(container, jobs, limit, isTrackerView = false) {
  if (!jobs.length) {
    container.innerHTML = `
      <div class="empty-state">
        <h3>${isTrackerView ? "Aún no tienes vacantes aquí" : "Sin vacantes con estos filtros"}</h3>
        <p>${
          isTrackerView
            ? "Abre cualquier oferta desde el Buscador y márcala como Guardada o Postulada para seguirla aquí."
            : "Prueba ampliando la fecha o quitando alguna palabra clave, o pulsa «Buscar vacantes» para consultar nuevas ofertas."
        }</p>
        ${
          isTrackerView
            ? ""
            : `<button class="btn btn-primary btn-sm" data-empty-search="1">Buscar vacantes ahora</button>`
        }
      </div>
    `;
    return;
  }

  const slice = jobs.slice(0, limit);
  const remaining = jobs.length - slice.length;
  const rowsHtml = slice.map((j) => buildMainRowHTML(j, isTrackerView)).join("");

  container.innerHTML = `
    <table class="jobs-table">
      <thead>
        <tr>
          <th>Vacante</th>
          <th>Modalidad</th>
          <th>${isTrackerView ? "Seguimiento" : "Fuente y fecha"}</th>
          <th class="status-cell">Estado</th>
        </tr>
      </thead>
      <tbody>${rowsHtml}</tbody>
    </table>
    ${
      remaining > 0
        ? `<div class="load-more-wrap">
            <button class="btn btn-subtle btn-sm" data-load-more="${isTrackerView ? "tracker" : "search"}">
              Cargar ${Math.min(PAGE_SIZE, remaining)} más (${remaining} restantes)
            </button>
          </div>`
        : ""
    }
  `;
}

// Inserta o quita solo la fila expandida sin reconstruir toda la tabla (instantáneo)
function toggleExpandInPlace(container, jobId, isTrackerView) {
  const map = isTrackerView ? state.trackerById : state.jobsById;
  const job = map.get(jobId);
  if (!job) return;

  const mainRow = container.querySelector(`tr.job-main-row[data-row-id="${CSS.escape(jobId)}"]`);
  if (!mainRow) return;

  const titleBtn = mainRow.querySelector(".job-title-btn");
  const existing = mainRow.nextElementSibling;
  const isAlreadyOpen = existing && existing.matches(`tr.job-expand-row[data-expand-for="${CSS.escape(jobId)}"]`);

  if (isAlreadyOpen) {
    existing.remove();
    mainRow.classList.remove("expanded");
    state.expandedIds.delete(jobId);
    if (titleBtn) titleBtn.setAttribute("aria-expanded", "false");
  } else {
    mainRow.insertAdjacentHTML("afterend", buildExpandRowHTML(job));
    mainRow.classList.add("expanded");
    state.expandedIds.add(jobId);
    if (titleBtn) titleBtn.setAttribute("aria-expanded", "true");
  }
}

function appendNextPage(container, isTrackerView) {
  const jobs = isTrackerView ? state.trackerJobs : state.jobs;
  const prevLimit = isTrackerView ? state.trackerLimit : state.visibleLimit;
  const nextLimit = prevLimit + PAGE_SIZE;
  if (isTrackerView) state.trackerLimit = nextLimit;
  else state.visibleLimit = nextLimit;

  const tbody = container.querySelector("tbody");
  if (!tbody) return;

  const slice = jobs.slice(prevLimit, nextLimit);
  if (slice.length) {
    tbody.insertAdjacentHTML("beforeend", slice.map((j) => buildMainRowHTML(j, isTrackerView)).join(""));
  }
  const remaining = jobs.length - nextLimit;
  const wrap = container.querySelector(".load-more-wrap");
  if (wrap) {
    if (remaining > 0) {
      const btn = wrap.querySelector("button");
      if (btn) btn.textContent = `Mostrar ${Math.min(PAGE_SIZE, remaining)} más (quedan ${remaining})`;
    } else {
      wrap.remove();
    }
  }
}

// Delegación de clics para las tablas de Buscador y Tracker (1 solo listener por contenedor)
function attachTableDelegation(container, isTrackerView) {
  container.addEventListener("click", async (e) => {
    const target = e.target.closest("button");
    if (!target) {
      // Clic en cualquier parte de la fila principal despliega o contrae la oferta
      const mainRow = e.target.closest("tr.job-main-row");
      if (mainRow && mainRow.dataset.rowId) {
        toggleExpandInPlace(container, mainRow.dataset.rowId, isTrackerView);
      }
      return;
    }

    if (target.dataset.emptySearch) {
      triggerLiveSearch();
      return;
    }
    if (target.dataset.loadMore) {
      appendNextPage(container, isTrackerView);
      return;
    }
    if (target.dataset.toggleExpand) {
      toggleExpandInPlace(container, target.dataset.toggleExpand, isTrackerView);
      return;
    }
    if (target.dataset.openUrl) {
      try {
        await api("/api/open-url", { method: "POST", body: JSON.stringify({ url: target.dataset.openUrl }) });
      } catch (_) {
        window.open(target.dataset.openUrl, "_blank");
      }
      return;
    }
    if (target.dataset.verifyJob) {
      const jid = target.dataset.verifyJob;
      target.disabled = true;
      target.textContent = "Verificando…";
      try {
        const res = await api(`/api/jobs/${jid}/verify`, { method: "POST" });
        if (res.verified) {
          const srcTxt = res.verified_source === "jsonld" ? "datos oficiales" : "página completa";
          showToast(`Verificada (${srcTxt}): ${res.job.work_mode} · ${(res.job.modalities || []).join(", ")}`);
          await refreshCurrentViews();
        } else {
          showToast(res.error || "No se pudo verificar la página de esta oferta.");
        }
      } catch (err) {
        showToast(`Error al verificar: ${err.message}`);
      } finally {
        target.disabled = false;
        target.textContent = "Verificar oferta";
      }
      return;
    }
    if (target.dataset.fbJob) {
      const jid = target.dataset.fbJob;
      const field = target.dataset.fbField;
      const val = target.dataset.fbVal;
      target.disabled = true;
      try {
        const res = await api(`/api/jobs/${jid}/feedback`, {
          method: "POST",
          body: JSON.stringify({ field, correct_value: val, reason: `1-click UI (${val})` }),
        });
        if (field === "spam") {
          state.expandedIds.delete(jid);
          showToast(`Marcada como spam/agencia y descartada (feedback #${res.feedback_total}).`);
        } else {
          showToast(`Etiqueta corregida a "${val}" (feedback #${res.feedback_total}).`);
        }
        await refreshCurrentViews();
      } catch (err) {
        showToast(`Error guardando corrección: ${err.message}`);
      } finally {
        target.disabled = false;
      }
      return;
    }

    const map = isTrackerView ? state.trackerById : state.jobsById;
    if (target.dataset.actionSave) {
      openConfirmModal(map.get(target.dataset.actionSave), "Guardada");
    } else if (target.dataset.actionApply) {
      openConfirmModal(map.get(target.dataset.actionApply), "Postulada");
    } else if (target.dataset.actionFollowup) {
      openConfirmModal(map.get(target.dataset.actionFollowup), "Seguimiento");
    } else if (target.dataset.actionDiscard) {
      openConfirmModal(map.get(target.dataset.actionDiscard), "Descartada");
    }
  });

  // Carga automática al acercarse al final del scroll
  container.addEventListener(
    "scroll",
    () => {
      const jobs = isTrackerView ? state.trackerJobs : state.jobs;
      const currLimit = isTrackerView ? state.trackerLimit : state.visibleLimit;
      if (currLimit >= jobs.length) return;
      if (container.scrollTop + container.clientHeight >= container.scrollHeight - 240) {
        appendNextPage(container, isTrackerView);
      }
    },
    { passive: true }
  );
}

// Modal de confirmación (Guardar, Postular, Seguimiento y Descartar)
function openConfirmModal(job, targetStatus) {
  if (!job) return;
  const isDiscard = targetStatus === "Descartada";
  const today = todayLocalISO();
  const autoDate = isDiscard ? (job.followup_date || "") : (job.followup_date || today);
  state.pendingConfirm = { job, targetStatus, followupDate: autoDate };

  const titles = {
    Guardada: "¿Guardar esta oferta?",
    Postulada: "¿Marcar como Postulada?",
    Seguimiento: "¿Mover a Seguimiento?",
    Descartada: "¿Descartar esta oferta?",
  };
  $("confirm-title").textContent = titles[targetStatus] || "Confirmar cambio";
  $("confirm-sub").textContent = `${job.title} — ${job.company}`;
  $("confirm-date-info").textContent = isDiscard
    ? "Se moverá a Descartadas y dejará de salir en el buscador principal (puedes verla luego en el Tracker)."
    : `Fecha de seguimiento asignada automáticamente: ${autoDate}`;
  $("confirm-note").value = job.notes || "";

  if (state.enableCv && !isDiscard) {
    $("confirm-cv-group").style.display = "flex";
    $("confirm-cv").value = job.cv_used || "";
  } else {
    $("confirm-cv-group").style.display = "none";
  }

  $("btn-confirm-ok").className = isDiscard ? "btn btn-danger-soft" : "btn btn-primary";
  $("btn-confirm-ok").textContent = isDiscard ? "Sí, descartar" : "Confirmar";
  $("confirm-backdrop").classList.add("open");
  setTimeout(() => $("confirm-note").focus(), 40);
}

function closeConfirmModal() {
  $("confirm-backdrop").classList.remove("open");
  state.pendingConfirm = null;
}

async function submitConfirmModal() {
  if (!state.pendingConfirm) return;
  const { job, targetStatus, followupDate } = state.pendingConfirm;
  const payload = {
    status: targetStatus,
    notes: $("confirm-note").value.trim(),
  };
  if (targetStatus !== "Descartada") {
    payload.followup_date = followupDate;
    if (state.enableCv) {
      payload.cv_used = $("confirm-cv").value.trim();
    }
  }

  await api(`/api/jobs/${job.id}/tracker`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
  if (targetStatus === "Descartada") {
    state.expandedIds.delete(job.id);
  }
  closeConfirmModal();

  const msgs = {
    Guardada: `Guardada (seguimiento: ${followupDate}).`,
    Postulada: `Marcada como Postulada (seguimiento: ${followupDate}).`,
    Seguimiento: `Actualizada en Seguimiento (${followupDate}).`,
    Descartada: "Vacante marcada como Descartada.",
  };
  showToast(msgs[targetStatus] || "Estado actualizado.");
  await refreshCurrentViews();
}

async function refreshCurrentViews() {
  await queryJobs();
  if (state.view === "tracker") {
    await loadTrackerJobs();
  }
}

// Ejecución de búsquedas en vivo y barra de progreso
async function triggerLiveSearch() {
  const chosen = Array.from(state.selectedSources).filter((id) => {
    const src = state.sources.find((x) => x.id === id);
    return src && src.healthy;
  });
  if (!chosen.length) {
    showToast("Selecciona al menos una fuente disponible en la pestaña Fuentes.");
    setView("sources");
    return;
  }

  $("btn-run-search").disabled = true;
  try {
    await api("/api/search/run", {
      method: "POST",
      body: JSON.stringify({
        sources: chosen,
        time_window: state.filters.time_window,
        modalities: state.filters.modalities,
        work_modes: state.filters.work_modes,
        language: state.filters.language,
        regions: state.filters.regions,
        countries: state.filters.countries,
        us_subregions: state.filters.countries.includes("Estados Unidos") ? state.filters.us_subregions : [],
        include_tags: state.filters.include_tags,
        exclusive_tags: state.filters.exclusive_tags,
        exclude_tags: state.filters.exclude_tags,
      }),
    });
    startSearchPolling();
  } catch (e) {
    showToast(e.message);
    $("btn-run-search").disabled = false;
  }
}

function startSearchPolling() {
  const banner = $("progress-banner");
  banner.classList.add("visible");
  clearInterval(state.pollTimer);

  const poll = async () => {
    try {
      const st = await api("/api/search/status");
      const total = Math.max(1, st.total_sources || 1);
      const done = st.completed_sources || 0;
      const pct = Math.round((done / total) * 100);
      $("progress-fill").style.width = `${pct}%`;
      $("progress-label").textContent = st.running
        ? `Consultando fuentes (${done}/${total})…`
        : `Búsqueda finalizada (${done}/${total} fuentes)`;
      $("progress-stats").textContent = `${st.total_raw || 0} leídas · ${st.total_new || 0} nuevas`;

      const pills = Object.entries(st.source_progress || {})
        .map(([sid, info]) => {
          const src = state.sources.find((x) => x.id === sid);
          const name = src ? src.name : sid;
          const cls = info.status === "done" ? "done" : info.status === "error" ? "error" : "";
          const suffix =
            info.status === "done"
              ? ` (${info.count})`
              : info.status === "error"
              ? " (error)"
              : info.status === "running"
              ? "..."
              : "";
          return `<span class="prog-pill ${cls}" title="${escapeHtml(info.error || "")}">${escapeHtml(name + suffix)}</span>`;
        })
        .join("");
      $("progress-sources").innerHTML = pills;

      if (!st.running) {
        clearInterval(state.pollTimer);
        $("btn-run-search").disabled = false;
        await loadSources(false);
        await queryJobs();
        showToast(`Búsqueda lista: ${st.total_new || 0} vacantes nuevas agregadas.`);
        setTimeout(() => banner.classList.remove("visible"), 5000);
      }
    } catch (_) {}
  };

  poll();
  state.pollTimer = setInterval(poll, 750);
}

// Vista del tracker
async function refreshStatsBadges() {
  try {
    const data = await api("/api/stats");
    const byStatus = (data.jobs && data.jobs.by_status) || {};
    const tracked = (byStatus.Guardada || 0) + (byStatus.Postulada || 0) + (byStatus.Seguimiento || 0);
    $("badge-tracker").textContent = String(tracked);
    renderTrackerKPIs(byStatus);
  } catch (_) {}
}

function renderTrackerKPIs(byStatus) {
  const cats = ["Guardada", "Postulada", "Seguimiento", "Descartada"];
  $("tracker-kpis").innerHTML = cats
    .map(
      (st) => `
      <button class="kpi-btn ${state.trackerFilter === st ? "active" : ""}" data-tracker-st="${st}">
        <span>${st}</span>
        <span class="kpi-num">${byStatus[st] || 0}</span>
      </button>
    `
    )
    .join("");
}

async function loadTrackerJobs() {
  const data = await api("/api/jobs/query", {
    method: "POST",
    body: JSON.stringify({
      time_window: "all",
      statuses: [state.trackerFilter],
      limit: 5000,
    }),
  });
  state.trackerJobs = data.jobs || [];
  state.trackerById = new Map(state.trackerJobs.map((j) => [j.id, j]));
  state.trackerLimit = PAGE_SIZE;
  await refreshStatsBadges();
  renderJobsTable($("tracker-container"), state.trackerJobs, state.trackerLimit, true);
}

// Presets guardados
async function loadPresets() {
  const data = await api("/api/presets");
  const list = data.presets || [];
  const countEl = $("presets-count");
  if (countEl) countEl.textContent = String(list.length);
  const box = $("presets-list");
  if (!list.length) {
    box.innerHTML = `<div style="font-size:12px; color:var(--text-muted);">Guarda tus filtros favoritos aquí.</div>`;
    return;
  }
  box.innerHTML = list
    .map(
      (p) => `
      <div class="preset-item">
        <button class="preset-name" data-load-preset="${p.id}">${escapeHtml(p.name)}</button>
        <button class="link-btn" style="color:var(--text-muted); text-decoration:none;" data-del-preset="${p.id}" aria-label="Eliminar preset" title="Eliminar">&times;</button>
      </div>
    `
    )
    .join("");
  box._presets = list;
}

async function savePreset() {
  const inp = $("input-preset-name");
  const name = inp.value.trim();
  if (!name) {
    showToast("Escribe un nombre para el preset.");
    return;
  }
  await api("/api/presets", {
    method: "POST",
    body: JSON.stringify({
      name,
      config: { ...state.filters, selected_sources: Array.from(state.selectedSources) },
    }),
  });
  inp.value = "";
  loadPresets();
  showToast(`Preset "${name}" guardado.`);
}

// Exportación a CSV y Markdown
async function exportFiltered(fmt) {
  try {
    const payload =
      state.view === "tracker"
        ? { time_window: "all", statuses: [state.trackerFilter], limit: 2000 }
        : buildFilterPayload();
    const res = await api(`/api/export/save/${fmt}`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
    showToast(`Exportadas ${res.count} vacantes en ${res.path}`);
  } catch (e) {
    showToast(`Error al exportar: ${e.message}`);
  }
}

// Arranque y eventos de la interfaz
async function init() {
  initTheme();
  state.meta = await api("/api/meta");
  state.enableCv = Boolean(state.meta.enable_cv);
  if (state.enableCv) {
    $("brand-title").textContent = "JobFinder (Personal)";
    $("cv-datalist").innerHTML = (state.meta.cv_suggestions || [])
      .filter(Boolean)
      .map((cv) => `<option value="${escapeHtml(cv)}"></option>`)
      .join("");
  }

  $("pills-country").innerHTML = (state.meta.countries || [])
    .filter((c) => c !== "Global")
    .map((c) => `<button class="toggle-pill" data-val="${escapeHtml(c)}">${escapeHtml(c)}</button>`)
    .join("");

  $("pills-us-subregion").innerHTML = (state.meta.us_subregions || [])
    .map((r) => `<button class="toggle-pill" data-val="${escapeHtml(r)}">${escapeHtml(r)}</button>`)
    .join("");

  // Delegación global en contenedores dinámicos (0 listeners duplicados al re-renderizar)
  attachTableDelegation($("jobs-container"), false);
  attachTableDelegation($("tracker-container"), true);

  $("sources-container").addEventListener("change", (e) => {
    const chk = e.target;
    if (!chk.matches('input[type="checkbox"][data-source-id]')) return;
    const id = chk.dataset.sourceId;
    if (chk.checked) state.selectedSources.add(id);
    else state.selectedSources.delete(id);
    renderSources();
    if (state.filters.only_selected_sources) queryJobs();
  });

  $("tracker-kpis").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-tracker-st]");
    if (!btn) return;
    state.trackerFilter = btn.dataset.trackerSt;
    loadTrackerJobs();
  });

  $("include-chips").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-rm-inc]");
    if (!btn) return;
    state.filters.include_tags.splice(Number(btn.dataset.rmInc), 1);
    renderTagChips();
    queryJobs();
  });

  $("exclude-chips").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-rm-exc]");
    if (!btn) return;
    state.filters.exclude_tags.splice(Number(btn.dataset.rmExc), 1);
    renderTagChips();
    queryJobs();
  });

  $("presets-list").addEventListener("click", async (e) => {
    const delBtn = e.target.closest("[data-del-preset]");
    if (delBtn) {
      await api(`/api/presets/${delBtn.dataset.delPreset}`, { method: "DELETE" });
      loadPresets();
      return;
    }
    const loadEl = e.target.closest("[data-load-preset]");
    if (loadEl) {
      const list = $("presets-list")._presets || [];
      const p = list.find((x) => x.id === Number(loadEl.dataset.loadPreset));
      if (!p) return;
      state.filters = { ...state.filters, ...p.config };
      if (Array.isArray(p.config.selected_sources)) {
        state.selectedSources = new Set(p.config.selected_sources);
        renderSources();
      }
      syncFilterUI();
      queryJobs();
      showToast(`Preset "${p.name}" aplicado.`);
    }
  });

  // Toggle modo claro / oscuro
  $("btn-theme-toggle").addEventListener("click", () => {
    const curr = document.documentElement.getAttribute("data-theme") || "light";
    applyTheme(curr === "dark" ? "light" : "dark", true);
  });

  document.querySelectorAll(".nav-tab").forEach((b) => {
    b.addEventListener("click", () => setView(b.dataset.view));
  });
  $("btn-go-sources").addEventListener("click", () => setView("sources"));

  $("btn-add-include-tag").addEventListener("click", addIncludeTag);
  $("input-include-tag").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      addIncludeTag();
    }
  });
  $("btn-clear-tags").addEventListener("click", () => {
    state.filters.include_tags = [];
    renderTagChips();
    queryJobs();
  });
  $("chk-exclusive-tags").addEventListener("change", (e) => {
    state.filters.exclusive_tags = e.target.checked;
    renderTagChips();
    queryJobs();
  });

  $("btn-add-exclude-tag").addEventListener("click", addExcludeTag);
  $("input-exclude-tag").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      addExcludeTag();
    }
  });

  $("seg-time").querySelectorAll(".seg-btn").forEach((b) => {
    b.addEventListener("click", () => {
      state.filters.time_window = b.dataset.val;
      syncFilterUI();
      queryJobs();
    });
  });

  $("seg-language").querySelectorAll(".seg-btn").forEach((b) => {
    b.addEventListener("click", () => {
      state.filters.language = b.dataset.val;
      syncFilterUI();
      queryJobs();
    });
  });

  function bindToggleGroup(containerId, key) {
    $(containerId).querySelectorAll(".toggle-pill").forEach((b) => {
      b.addEventListener("click", () => {
        const val = b.dataset.val;
        const arr = state.filters[key];
        const idx = arr.indexOf(val);
        if (idx >= 0) arr.splice(idx, 1);
        else arr.push(val);
        syncFilterUI();
        queryJobs();
      });
    });
  }
  bindToggleGroup("pills-modality", "modalities");
  bindToggleGroup("pills-work-mode", "work_modes");
  bindToggleGroup("pills-region", "regions");
  bindToggleGroup("pills-country", "countries");
  bindToggleGroup("pills-us-subregion", "us_subregions");

  $("btn-clear-us-sub").addEventListener("click", () => {
    state.filters.us_subregions = [];
    syncFilterUI();
    queryJobs();
  });

  let quickTimer = null;
  $("input-quick-search").addEventListener("input", (e) => {
    state.filters.query_text = e.target.value;
    clearTimeout(quickTimer);
    quickTimer = setTimeout(queryJobs, 140);
  });
  $("chk-hide-discarded").addEventListener("change", (e) => {
    state.filters.hide_discarded = e.target.checked;
    queryJobs();
  });
  $("chk-only-selected-sources").addEventListener("change", (e) => {
    state.filters.only_selected_sources = e.target.checked;
    queryJobs();
  });
  if ($("chk-hide-low-conf")) {
    $("chk-hide-low-conf").addEventListener("change", (e) => {
      state.filters.hide_low_confidence = e.target.checked;
      queryJobs();
    });
  }
  if ($("btn-reanalyze")) {
    $("btn-reanalyze").addEventListener("click", async () => {
      const btn = $("btn-reanalyze");
      const menu = $("tools-menu");
      if (menu) menu.removeAttribute("open");
      btn.disabled = true;
      btn.textContent = "Reanalizando…";
      showToast("Reanalizando vacantes guardadas…");
      try {
        const res = await api("/api/reanalyze", { method: "POST" });
        showToast(
          `Reanalizadas ${res.total_processed} vacantes (${res.changed_work_mode} modalidades y ${res.changed_modality} horarios corregidos).`
        );
        await refreshCurrentViews();
      } catch (err) {
        showToast(`Error reanalizando BD: ${err.message}`);
      } finally {
        btn.disabled = false;
        btn.textContent = "Reanalizar vacantes";
      }
    });
  }

  // Cierra el menú Herramientas al hacer clic fuera o pulsar Escape
  document.addEventListener("click", (e) => {
    const menu = $("tools-menu");
    if (menu && menu.hasAttribute("open") && !menu.contains(e.target)) {
      menu.removeAttribute("open");
    }
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      const menu = $("tools-menu");
      if (menu && menu.hasAttribute("open")) menu.removeAttribute("open");
      if ($("confirm-backdrop").classList.contains("open")) closeConfirmModal();
    }
  });

  $("btn-select-all-sources").addEventListener("click", () => {
    state.sources.forEach((s) => {
      if (s.healthy) state.selectedSources.add(s.id);
    });
    renderSources();
    if (state.filters.only_selected_sources) queryJobs();
  });
  $("btn-deselect-all-sources").addEventListener("click", () => {
    state.selectedSources.clear();
    renderSources();
    if (state.filters.only_selected_sources) queryJobs();
  });
  $("btn-check-health").addEventListener("click", runHealthCheck);

  $("btn-run-search").addEventListener("click", triggerLiveSearch);
  $("btn-reset-filters").addEventListener("click", () => {
    state.filters = {
      time_window: "48h",
      modalities: [],
      work_modes: [],
      language: "Ambos",
      regions: [],
      countries: [],
      us_subregions: [],
      include_tags: [],
      exclusive_tags: false,
      exclude_tags: [],
      query_text: "",
      hide_discarded: true,
      only_selected_sources: false,
      hide_low_confidence: false,
    };
    syncFilterUI();
    queryJobs();
  });
  $("btn-save-preset").addEventListener("click", savePreset);
  $("btn-export-csv").addEventListener("click", () => {
    const menu = $("tools-menu");
    if (menu) menu.removeAttribute("open");
    exportFiltered("csv");
  });
  $("btn-export-md").addEventListener("click", () => {
    const menu = $("tools-menu");
    if (menu) menu.removeAttribute("open");
    exportFiltered("md");
  });
  $("btn-seed-demo").addEventListener("click", async () => {
    const menu = $("tools-menu");
    if (menu) menu.removeAttribute("open");
    const res = await api("/api/seed", { method: "POST" });
    showToast(`Cargadas ${res.inserted} vacantes demo nuevas (total BD: ${res.total}).`);
    state.filters.time_window = "7d";
    syncFilterUI();
    queryJobs();
  });

  $("btn-confirm-cancel").addEventListener("click", closeConfirmModal);
  $("confirm-backdrop").addEventListener("click", (e) => {
    if (e.target === $("confirm-backdrop")) closeConfirmModal();
  });
  $("btn-confirm-ok").addEventListener("click", submitConfirmModal);

  syncFilterUI();
  await loadSources(true);
  await loadPresets();
  await queryJobs();

  if (state.sources.some((s) => !s.checked)) {
    runHealthCheck();
  }
}

init().catch((err) => {
  console.error(err);
  showToast(`Error iniciando JobFinder: ${err.message}`);
});
