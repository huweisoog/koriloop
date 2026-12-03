/**
 * View: 错题本 (Error Book, Audio Replay & 14-Day Anti-Fossilization Analytics)
 */
import { api } from "/js/api.js";
import { sharedPlayer } from "/js/audio.js";
import {
  getState,
  escapeHtml,
  categoryLabel,
  statusLabel,
  showToast,
} from "/js/state.js";

const localState = {
  status: "",
  category: "",
  lessonId: "",
  items: [],
  analytics: null,
  loading: false,
  loadedOnce: false,
};

async function loadErrorsAndAnalytics(container) {
  localState.loading = true;
  try {
    const [errRes, analyticsRes] = await Promise.all([
      api.getErrors({
        status: localState.status,
        category: localState.category,
        lessonId: localState.lessonId,
      }),
      api.getAnalytics(),
    ]);
    localState.items = errRes.items || [];
    localState.analytics = analyticsRes;
    localState.loadedOnce = true;
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    localState.loading = false;
    renderErrorsView(container, { skipAutoLoad: true });
  }
}

export function renderErrorsView(container, { skipAutoLoad = false, tabChanged = false } = {}) {
  if (!skipAutoLoad && (tabChanged || !localState.loadedOnce) && !localState.loading) {
    container.innerHTML = `<div class="loading-card">正在加载错题本与归因统计...</div>`;
    loadErrorsAndAnalytics(container);
    return;
  }

  const { settings } = getState();
  const analytics = localState.analytics;
  const clusters = analytics?.top_clusters || [];

  container.innerHTML = `
    <div class="card">
      <div class="card-header">
        <div>
          <h2 class="card-title">错题本与闭环归因分析</h2>
          <p class="card-subtitle">按状态、错误类别与课程筛选，支持回放历史原声录音与标准修正对比。</p>
        </div>
        <button type="button" class="btn btn-sm" id="btn-errors-refresh" ${localState.loading ? "disabled" : ""}>
          ${localState.loading ? "刷新中..." : "刷新数据"}
        </button>
      </div>

      ${
        analytics
          ? `
        <div class="stats-row" style="margin-bottom:14px;">
          <div class="stat-box">
            <div class="stat-label">今日闭环</div>
            <div class="stat-value" style="color:var(--success);">${escapeHtml(analytics.closed_today)}</div>
          </div>
          <div class="stat-box">
            <div class="stat-label">近 7 天闭环</div>
            <div class="stat-value">${escapeHtml(analytics.closed_7d)}</div>
          </div>
          <div class="stat-box">
            <div class="stat-label">待闭环 (Open)</div>
            <div class="stat-value" style="color:var(--warn);">${escapeHtml(analytics.open_count)}</div>
          </div>
          <div class="stat-box">
            <div class="stat-label">已彻底掌握 (Mastered)</div>
            <div class="stat-value" style="color:var(--primary);">${escapeHtml(analytics.mastered_count)}</div>
          </div>
        </div>`
          : ""
      }

      ${
        clusters.length > 0
          ? `
        <div class="alert alert-warn" style="margin-bottom:14px;">
          <strong>14 天 Top-${clusters.length} 高频固化错因：</strong>
          ${clusters
            .map(
              (c) =>
                `<span class="badge badge-warn" style="margin-left:6px;">${escapeHtml(categoryLabel(c.category))} · ${escapeHtml(c.grammar_tag)} (${escapeHtml(c.count)}次)</span>`
            )
            .join("")}
        </div>`
          : ""
      }

      <div class="form-grid" style="margin-bottom:14px;">
        <div class="field">
          <label for="filter-status">状态筛选</label>
          <select id="filter-status" class="select">
            <option value="" ${localState.status === "" ? "selected" : ""}>全部状态</option>
            <option value="open" ${localState.status === "open" ? "selected" : ""}>待闭环 (open)</option>
            <option value="retested_today" ${localState.status === "retested_today" ? "selected" : ""}>今日已重说 (retested_today)</option>
            <option value="scheduled" ${localState.status === "scheduled" ? "selected" : ""}>间隔巩固中 (scheduled)</option>
            <option value="mastered" ${localState.status === "mastered" ? "selected" : ""}>已掌握 (mastered)</option>
          </select>
        </div>

        <div class="field">
          <label for="filter-category">错因类别</label>
          <select id="filter-category" class="select">
            <option value="" ${localState.category === "" ? "selected" : ""}>全部类别</option>
            <option value="phonetics" ${localState.category === "phonetics" ? "selected" : ""}>发音/音变</option>
            <option value="particle" ${localState.category === "particle" ? "selected" : ""}>助词</option>
            <option value="ending_honorific" ${localState.category === "ending_honorific" ? "selected" : ""}>词尾/敬语</option>
            <option value="grammar" ${localState.category === "grammar" ? "selected" : ""}>语法</option>
            <option value="naturalness" ${localState.category === "naturalness" ? "selected" : ""}>地道表达</option>
          </select>
        </div>

        <div class="field">
          <label for="filter-lesson">课程 ID 筛选</label>
          <input id="filter-lesson" class="input" type="text" placeholder="如 s0_01 或留空" value="${escapeHtml(localState.lessonId)}" />
        </div>
      </div>

      <div class="error-list">
        ${
          localState.items.length === 0
            ? `<div class="alert">当前筛选条件下暂无错题记录。</div>`
            : localState.items
                .map(
                  (item) => `
              <div class="error-row">
                <div class="btn-row" style="justify-content:space-between; margin-bottom:6px;">
                  <div class="btn-row">
                    <span class="badge">${escapeHtml(categoryLabel(item.category))}</span>
                    <span class="badge badge-neutral">${escapeHtml(item.grammar_tag)}</span>
                    <span class="badge badge-neutral">课程 ${escapeHtml(item.lesson_id)}</span>
                    <span class="badge ${
                      item.status === "mastered"
                        ? "badge-success"
                        : item.status === "open"
                          ? "badge-warn"
                          : "badge-neutral"
                    }">${escapeHtml(statusLabel(item.status))}</span>
                  </div>
                  <span class="muted">连对 ${escapeHtml(item.consecutive_passes)} 次 · 下次复习 ${escapeHtml(item.next_review_at ? item.next_review_at.slice(0, 10) : "待闭环")}</span>
                </div>

                <div class="muted">原话：${escapeHtml(item.user_said)}</div>
                <div style="margin-top:4px;">根因：${escapeHtml(item.root_cause)}</div>
                <div style="margin-top:4px;">最小修正：<strong class="ko-text issue-fix">${escapeHtml(item.minimal_fix_ko)}</strong></div>
                ${item.natural_ko ? `<div class="muted" style="margin-top:2px;">地道表达：<span class="ko-text">${escapeHtml(item.natural_ko)}</span></div>` : ""}

                <div class="btn-row" style="margin-top:10px;">
                  <button type="button" class="btn btn-sm" data-err-tts="${escapeHtml(item.minimal_fix_ko || item.natural_ko)}">▶ 听标准修正音</button>
                  ${
                    item.user_audio_path
                      ? `<button type="button" class="btn btn-sm" data-err-rec="${escapeHtml(item.user_audio_path)}">▶ 回放我的原录音</button>`
                      : `<span class="muted">（文本提交，无原声录音）</span>`
                  }
                </div>
              </div>`
                )
                .join("")
        }
      </div>
    </div>
  `;

  container.querySelector("#btn-errors-refresh")?.addEventListener("click", () => {
    loadErrorsAndAnalytics(container);
  });

  container.querySelector("#filter-status")?.addEventListener("change", (e) => {
    localState.status = e.target.value;
    loadErrorsAndAnalytics(container);
  });

  container.querySelector("#filter-category")?.addEventListener("change", (e) => {
    localState.category = e.target.value;
    loadErrorsAndAnalytics(container);
  });

  container.querySelector("#filter-lesson")?.addEventListener("change", (e) => {
    localState.lessonId = e.target.value.trim();
    loadErrorsAndAnalytics(container);
  });

  container.querySelectorAll("[data-err-tts]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        const tts = await api.synthesizeTts(
          btn.dataset.errTts,
          settings?.tts_voice,
          settings?.tts_rate
        );
        await sharedPlayer.playUrl(tts.audio_url);
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  });

  container.querySelectorAll("[data-err-rec]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        await sharedPlayer.playUrl(btn.dataset.errRec);
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  });
}
