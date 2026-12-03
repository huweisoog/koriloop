/**
 * View: 今日训练 (Today Dashboard)
 */
import { api } from "/js/api.js";
import {
  getState,
  refreshToday,
  refreshSettings,
  setTab,
  escapeHtml,
  categoryLabel,
  calibrationSummaryText,
  showToast,
} from "/js/state.js";

export function renderTodayView(container) {
  const { today } = getState();
  if (!today) {
    container.innerHTML = `<div class="loading-card">正在读取今日训练计划...</div>`;
    return;
  }

  const { session, lesson, calibration, top_clusters, recommend_drill } = today;
  const rp = lesson.roleplay_prompt || {};
  const stageLabel =
    lesson.stage === 0
      ? "Stage 0 · 音变与核心句架"
      : lesson.stage === 1
        ? "Stage 1 · 日常生活场景"
        : "Stage 2 · TOPIK 3 叙事协商";

  const showCalibAction = calibration && calibration.action !== "hold";
  const calibActionLabel =
    calibration?.action === "upgrade"
      ? `一键升至 L${calibration.recommended_level} · ${calibration.recommended_rate}`
      : `一键调整至 L${calibration.recommended_level} · ${calibration.recommended_rate}`;

  container.innerHTML = `
    <div class="card">
      <div class="card-header">
        <div>
          <div class="btn-row" style="margin-bottom:6px;">
            <span class="badge">${escapeHtml(stageLabel)}</span>
            <span class="badge badge-neutral">L${escapeHtml(session.level)}</span>
            ${lesson.phonetic_focus ? `<span class="badge badge-warn">音变重点：${escapeHtml(lesson.phonetic_focus)}</span>` : ""}
          </div>
          <h2 class="card-title">${escapeHtml(lesson.title_zh)} · <span class="ko-text">${escapeHtml(lesson.title_ko)}</span></h2>
          <p class="card-subtitle">${escapeHtml(rp.scenario_zh || "")}（目标：${escapeHtml(rp.goal_zh || "完成今日4步闭环")}）</p>
        </div>
        <div class="btn-row">
          <button type="button" class="btn" id="btn-switch-lesson">切换课程</button>
          <button type="button" class="btn btn-primary" id="btn-start-next-step">继续今日下一步</button>
        </div>
      </div>

      <div class="stats-row">
        <div class="stat-box">
          <div class="stat-label">今日闭环纠错数</div>
          <div class="stat-value" style="color:var(--success);">${escapeHtml(today.closed_today_count)}</div>
        </div>
        <div class="stat-box">
          <div class="stat-label">近 7 天闭环</div>
          <div class="stat-value">${escapeHtml(today.closed_7d_count)}</div>
        </div>
        <div class="stat-box">
          <div class="stat-label">累计闭环总数</div>
          <div class="stat-value">${escapeHtml(today.closed_total_count)}</div>
        </div>
        <div class="stat-box">
          <div class="stat-label">连续训练</div>
          <div class="stat-value">${escapeHtml(today.streak_days)} 天</div>
        </div>
      </div>
    </div>

    ${
      top_clusters && top_clusters.length > 0
        ? `
      <div class="card ${recommend_drill ? "alert-warn" : ""}" style="${recommend_drill ? "border-color:#f59e0b;" : ""}">
        <div class="card-header">
          <div>
            <h3 class="card-title">14 天高频防固化警报（Top-${top_clusters.length} 错误簇）</h3>
            <p class="card-subtitle">系统检测到近期反复出现的薄弱点，建议生成 15 分钟专项跟读与对话纠偏。</p>
          </div>
          <button type="button" class="btn btn-warn" id="btn-generate-drill">生成15分钟专项练习</button>
        </div>
        <div class="form-grid">
          ${top_clusters
            .map(
              (c, idx) => `
            <div class="stat-box" style="background:#fff;">
              <div class="btn-row" style="justify-content:space-between;">
                <strong>#${idx + 1} ${escapeHtml(categoryLabel(c.category))} · ${escapeHtml(c.grammar_tag)}</strong>
                <span class="badge badge-warn">出现 ${escapeHtml(c.count)} 次（未掌握 ${escapeHtml(c.open_count)}）</span>
              </div>
              <div class="muted" style="margin-top:6px;">
                代表修正：${(c.sample_fixes || []).map((f) => escapeHtml(f)).join(" / ") || "暂无"}
              </div>
            </div>`
            )
            .join("")}
        </div>
      </div>`
        : ""
    }

    <div class="card">
      <div class="card-header">
        <div>
          <h3 class="card-title">85% 最佳挑战区 · 动态难度校准</h3>
          <p class="card-subtitle">${escapeHtml(calibration?.reason_zh || "完成至少 3 轮角色实战后自动评估。")}</p>
        </div>
        <div class="btn-row">
          <span class="calibration-badge zone-${escapeHtml(calibration?.zone || "warming_up")}">
            ${escapeHtml(calibrationSummaryText(calibration))}
          </span>
          ${
            showCalibAction
              ? `<button type="button" class="btn btn-primary btn-sm" id="btn-apply-calibration">${escapeHtml(calibActionLabel)}</button>`
              : ""
          }
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-header">
        <div>
          <h3 class="card-title">今日 4 步闭环流程</h3>
          <p class="card-subtitle">以“闭环纠错数”而非被动时长衡量进步：先复测旧错，再跟读输入，然后实战暴露，最后当天重说闭环。</p>
        </div>
      </div>

      <div class="workflow-grid">
        <div class="workflow-card ${session.step_retest_done ? "done" : ""}">
          <div>
            <div class="btn-row" style="justify-content:space-between;">
              <strong>1. 间隔复测</strong>
              <span class="badge ${session.step_retest_done ? "badge-success" : "badge-neutral"}">
                ${session.step_retest_done ? "已完成" : `待测 ${today.retest_due_count} 条`}
              </span>
            </div>
            <p class="muted">跨课程、跨类别交错抽测到期错题与往日遗留。</p>
          </div>
          <button type="button" class="btn ${session.step_retest_done ? "" : "btn-primary"}" data-go="retest">进入复测</button>
        </div>

        <div class="workflow-card ${session.step_shadow_done ? "done" : ""}">
          <div>
            <div class="btn-row" style="justify-content:space-between;">
              <strong>2. 微素材跟读</strong>
              <span class="badge ${session.step_shadow_done ? "badge-success" : "badge-neutral"}">
                ${session.step_shadow_done ? "已完成" : `${(lesson.chunks || []).length} 语块`}
              </span>
            </div>
            <p class="muted">对照连音/鼻音化等音变提示，0.85x/1.0x 听读并做 A/B 对比。</p>
          </div>
          <button type="button" class="btn ${session.step_shadow_done ? "" : "btn-primary"}" data-go="shadow">开始跟读</button>
        </div>

        <div class="workflow-card ${session.step_roleplay_done ? "done" : ""}">
          <div>
            <div class="btn-row" style="justify-content:space-between;">
              <strong>3. 角色实战</strong>
              <span class="badge ${session.step_roleplay_done ? "badge-success" : "badge-neutral"}">
                ${session.step_roleplay_done ? "已开启" : `L${session.level}`}
              </span>
            </div>
            <p class="muted">与 AI 角色进行真实韩语对话，实时三栏错因归因。</p>
          </div>
          <button type="button" class="btn ${session.step_roleplay_done ? "" : "btn-primary"}" data-go="roleplay">进入实战</button>
        </div>

        <div class="workflow-card ${session.step_closure_done ? "done" : ""}">
          <div>
            <div class="btn-row" style="justify-content:space-between;">
              <strong>4. 闭环重说</strong>
              <span class="badge ${session.step_closure_done ? "badge-success" : "badge-warn"}">
                ${session.step_closure_done ? "今日已清零" : `待闭环 ${(today.closure_queue || []).length} 条`}
              </span>
            </div>
            <p class="muted">当天新暴露的问题必须当天正确重说通过才算闭环。</p>
          </div>
          <button type="button" class="btn ${session.step_closure_done ? "" : "btn-primary"}" data-go="closure">开始闭环</button>
        </div>
      </div>
    </div>
  `;

  container.querySelectorAll("[data-go]").forEach((btn) => {
    btn.addEventListener("click", () => setTab(btn.dataset.go));
  });

  container.querySelector("#btn-switch-lesson")?.addEventListener("click", () => {
    setTab("roadmap");
  });

  container.querySelector("#btn-start-next-step")?.addEventListener("click", () => {
    if (!session.step_retest_done) return setTab("retest");
    if (!session.step_shadow_done) return setTab("shadow");
    if (!session.step_roleplay_done) return setTab("roleplay");
    return setTab("closure");
  });

  container.querySelector("#btn-generate-drill")?.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    btn.textContent = "正在生成专项练习...";
    try {
      const res = await api.generateDrill(true);
      await refreshToday();
      showToast(`已生成专项课程：${res.lesson.title_zh}`, "success");
      setTab("shadow");
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "生成15分钟专项练习";
    }
  });

  container.querySelector("#btn-apply-calibration")?.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      await api.selectLesson(lesson.id, calibration.recommended_level);
      if (calibration.recommended_rate && calibration.recommended_rate !== calibration.current_rate) {
        await api.updateSettings({ tts_rate: calibration.recommended_rate });
      }
      await Promise.all([refreshToday(), refreshSettings()]);
      showToast(
        `已调整至 L${calibration.recommended_level}（语速 ${calibration.recommended_rate}）`,
        "success"
      );
    } catch (err) {
      showToast(err.message, "error");
      btn.disabled = false;
    }
  });
}
