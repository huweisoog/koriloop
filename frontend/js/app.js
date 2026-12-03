/**
 * KoriLoop ES6 Application Entry & Router
 */
import {
  subscribe,
  setTab,
  refreshToday,
  refreshSettings,
  calibrationSummaryText,
  escapeHtml,
  showToast,
} from "/js/state.js";
import { renderTodayView } from "/js/views/today.js";
import { renderRetestView } from "/js/views/retest.js";
import { renderShadowView } from "/js/views/shadow.js";
import { renderRoleplayView } from "/js/views/roleplay.js";
import { renderClosureView } from "/js/views/closure.js";
import { renderErrorsView } from "/js/views/errors.js";
import { renderRoadmapView } from "/js/views/roadmap.js";
import { renderSettingsView } from "/js/views/settings.js";

const VIEW_RENDERERS = {
  today: renderTodayView,
  retest: renderRetestView,
  shadow: renderShadowView,
  roleplay: renderRoleplayView,
  closure: renderClosureView,
  errors: renderErrorsView,
  roadmap: renderRoadmapView,
  settings: renderSettingsView,
};

function updateTopbarAndNav(state) {
  const { activeTab, today } = state;

  document.querySelectorAll("#main-nav .nav-item").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === activeTab);
  });

  if (!today) return;

  const dateLabel = document.getElementById("topbar-date-label");
  if (dateLabel) {
    dateLabel.textContent = `${today.date} · ${today.lesson?.title_zh || ""}`;
  }

  const closedEl = document.getElementById("metric-closed-today");
  if (closedEl) {
    closedEl.textContent = String(today.closed_today_count ?? 0);
  }

  const streakEl = document.getElementById("metric-streak-days");
  if (streakEl) {
    streakEl.textContent = `${today.streak_days ?? 0}天`;
  }

  const calibEl = document.getElementById("metric-calibration");
  if (calibEl) {
    calibEl.textContent = calibrationSummaryText(today.calibration);
    calibEl.className = `calibration-badge zone-${today.calibration?.zone || "warming_up"}`;
  }

  const session = today.session || {};
  const stepMap = [
    ["pill-retest", "retest", Boolean(session.step_retest_done)],
    ["pill-shadow", "shadow", Boolean(session.step_shadow_done)],
    ["pill-roleplay", "roleplay", Boolean(session.step_roleplay_done)],
    ["pill-closure", "closure", Boolean(session.step_closure_done)],
  ];
  for (const [id, tab, done] of stepMap) {
    const pill = document.getElementById(id);
    if (!pill) continue;
    pill.classList.toggle("done", done);
    pill.classList.toggle("current", activeTab === tab && !done);
  }

  const retestBadge = document.getElementById("nav-badge-retest");
  if (retestBadge) {
    const count = today.retest_due_count ?? (today.retest_queue || []).length;
    retestBadge.textContent = String(count);
    retestBadge.hidden = count <= 0;
  }

  const closureBadge = document.getElementById("nav-badge-closure");
  if (closureBadge) {
    const count = (today.closure_queue || []).length;
    closureBadge.textContent = String(count);
    closureBadge.hidden = count <= 0;
  }
}

let lastRenderedTab = null;

function renderActiveView(state) {
  const mount = document.getElementById("app-view");
  if (!mount) return;
  const tabChanged = lastRenderedTab !== state.activeTab;
  lastRenderedTab = state.activeTab;
  const renderer = VIEW_RENDERERS[state.activeTab] || renderTodayView;
  renderer(mount, { tabChanged });
}

function bindNavigation() {
  document.querySelectorAll("#main-nav .nav-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      setTab(btn.dataset.tab);
    });
  });

  document.querySelectorAll("#topbar-steps .step-pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      setTab(pill.dataset.nav);
    });
  });

  const syncFromHash = () => {
    const hashTab = window.location.hash.replace(/^#/, "");
    if (hashTab && VIEW_RENDERERS[hashTab]) {
      setTab(hashTab);
    }
  };
  window.addEventListener("hashchange", syncFromHash);
  syncFromHash();
}

async function bootstrap() {
  bindNavigation();

  subscribe((state) => {
    updateTopbarAndNav(state);
    renderActiveView(state);
  });

  try {
    await Promise.all([refreshSettings(), refreshToday()]);
  } catch (err) {
    showToast(`初始化数据失败：${err.message}`, "error", 6000);
    const mount = document.getElementById("app-view");
    if (mount) {
      mount.innerHTML = `
        <div class="card">
          <h2 class="card-title">无法连接到 KoriLoop 后端服务</h2>
          <p class="muted">${escapeHtml(err.message)}</p>
          <button type="button" class="btn btn-primary" id="btn-retry-boot">重试连接</button>
        </div>
      `;
      mount.querySelector("#btn-retry-boot")?.addEventListener("click", bootstrap);
    }
  }
}

bootstrap();
