/**
 * KoriLoop ES6 Application Entry & Router
 */
import { api } from "/js/api.js";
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

let navBound = false;
let subscribed = false;

function renderUnlockGate(mount) {
  mount.innerHTML = `
    <div class="card" style="max-width:460px; margin:24px auto;">
      <div class="card-header">
        <div>
          <h2 class="card-title">解锁 KoriLoop</h2>
          <p class="card-subtitle">当前服务已开启访问口令保护，请输入你在部署环境变量中设置的 <code>KORILOOP_ACCESS_TOKEN</code>。</p>
        </div>
      </div>
      <form id="auth-unlock-form">
        <div class="field" style="margin-bottom:14px;">
          <label for="auth-token-input">访问口令</label>
          <input id="auth-token-input" class="input" type="password" autocomplete="current-password" placeholder="输入访问口令" required />
        </div>
        <div class="btn-row">
          <button type="submit" class="btn btn-primary" id="btn-auth-unlock">解锁进入</button>
        </div>
      </form>
    </div>
  `;

  const input = mount.querySelector("#auth-token-input");
  input?.focus();

  mount.querySelector("#auth-unlock-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = mount.querySelector("#btn-auth-unlock");
    const token = (input?.value || "").trim();
    if (!token) return;
    if (btn) {
      btn.disabled = true;
      btn.textContent = "验证中...";
    }
    try {
      await api.login(token);
      showToast("验证通过，正在加载学习数据...", "success");
      await bootstrap();
    } catch (err) {
      showToast(err.message || "访问口令不正确", "error", 5000);
      if (btn) {
        btn.disabled = false;
        btn.textContent = "解锁进入";
      }
      input?.select();
    }
  });
}

async function bootstrap() {
  if (!navBound) {
    bindNavigation();
    navBound = true;
  }

  if (!subscribed) {
    subscribe((state) => {
      updateTopbarAndNav(state);
      renderActiveView(state);
    });
    subscribed = true;
  }

  try {
    const auth = await api.getAuthStatus();
    if (auth?.auth_required && !auth?.authenticated) {
      const mount = document.getElementById("app-view");
      if (mount) {
        renderUnlockGate(mount);
      }
      return;
    }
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
