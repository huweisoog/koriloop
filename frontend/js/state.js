/**
 * Reactive client-side store and shared display helpers.
 */
import { api } from "/js/api.js";

const listeners = new Set();

const state = {
  activeTab: "today",
  today: null,
  settings: null,
  activeSession: null,
  activeLesson: null,
  loading: false,
  lastError: null,
};

export function getState() {
  return state;
}

export function subscribe(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function notify() {
  for (const fn of listeners) {
    try {
      fn(state);
    } catch (err) {
      console.error("State subscriber error:", err);
    }
  }
}

export function setState(patch) {
  Object.assign(state, patch);
  notify();
}

export function setTab(tab) {
  if (state.activeTab !== tab) {
    state.activeTab = tab;
    if (window.location.hash !== `#${tab}`) {
      window.location.hash = `#${tab}`;
    }
    notify();
  }
}

export async function refreshToday(date) {
  const today = await api.getToday(date);
  setState({
    today,
    activeSession: today.session,
    activeLesson: today.lesson,
    lastError: null,
  });
  return today;
}

export async function refreshSettings() {
  const settings = await api.getSettings();
  setState({ settings });
  return settings;
}

export function escapeHtml(value) {
  if (value === null || value === undefined) return "";
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export const CATEGORY_LABELS = {
  phonetics: "发音/音变",
  particle: "助词",
  ending_honorific: "词尾/敬语",
  grammar: "语法",
  naturalness: "地道表达",
};

export const COLUMN_LABELS = {
  phonetics: "发音/音变",
  grammar_particle_honorific: "助词/语法/敬语",
  naturalness: "地道表达",
};

export const STATUS_LABELS = {
  open: "待闭环",
  retested_today: "今日已重说",
  scheduled: "间隔巩固中",
  mastered: "已掌握",
};

export const RATING_LABELS = {
  again: "再来一次",
  hard: "有点吃力",
  good: "顺利通过",
  easy: "非常地道",
};

export function categoryLabel(cat) {
  return CATEGORY_LABELS[cat] || cat || "其他";
}

export function statusLabel(status) {
  return STATUS_LABELS[status] || status || "";
}

export function calibrationSummaryText(calibration) {
  if (!calibration) return "热身中";
  const pct =
    calibration.avg_success_score !== null &&
    calibration.avg_success_score !== undefined
      ? `${Math.round(calibration.avg_success_score * 100)}%`
      : null;

  if (calibration.zone === "warming_up") {
    return pct ? `热身中 (${pct})` : "热身中 (待3轮实战)";
  }
  if (calibration.zone === "too_easy") {
    return `通过率 ${pct} · 建议升阶`;
  }
  if (calibration.zone === "too_hard") {
    return `通过率 ${pct} · 建议降阶/慢速`;
  }
  return `通过率 ${pct} · 最佳挑战区`;
}

export function showToast(message, type = "info", durationMs = 3600) {
  const container = document.getElementById("toast-container");
  if (!container) return;
  const el = document.createElement("div");
  el.className = `toast toast-${type}`;
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => {
    el.remove();
  }, durationMs);
}

export function renderAttributionCardHtml(issues = []) {
  const cols = {
    phonetics: [],
    grammar_particle_honorific: [],
    naturalness: [],
  };

  for (const issue of issues || []) {
    const colKey =
      issue.column && cols[issue.column]
        ? issue.column
        : issue.category === "phonetics"
          ? "phonetics"
          : issue.category === "naturalness"
            ? "naturalness"
            : "grammar_particle_honorific";
    cols[colKey].push(issue);
  }

  const renderCol = (key, title) => {
    const list = cols[key];
    const body =
      list.length === 0
        ? `<div class="issue-empty">本栏暂无问题</div>`
        : list
            .map(
              (item) => `
          <div class="issue-card">
            <div><span class="badge badge-neutral">${escapeHtml(item.grammar_tag || categoryLabel(item.category))}</span></div>
            <div class="muted" style="margin-top:4px;">你说：${escapeHtml(item.user_said || "-")}</div>
            <div style="margin-top:4px;">原因：${escapeHtml(item.root_cause || "")}</div>
            <div class="issue-fix" style="margin-top:4px;">最小修正：${escapeHtml(item.minimal_fix_ko || "")}</div>
            ${item.natural_ko ? `<div class="muted">更地道：${escapeHtml(item.natural_ko)}</div>` : ""}
          </div>`
            )
            .join("");

    return `
      <div class="attribution-col">
        <h4>${title}</h4>
        ${body}
      </div>`;
  };

  return `
    <div class="attribution-grid">
      ${renderCol("phonetics", "发音 / 音变")}
      ${renderCol("grammar_particle_honorific", "助词 / 语法 / 敬语")}
      ${renderCol("naturalness", "地道表达")}
    </div>`;
}

