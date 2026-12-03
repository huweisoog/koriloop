/**
 * View: 路线图 (Stage 0/1/2 Curriculum Roadmap & AI Scene Generation)
 */
import { api } from "/js/api.js";
import {
  getState,
  refreshToday,
  setTab,
  escapeHtml,
  showToast,
} from "/js/state.js";

const localState = {
  stageFilter: "all",
  lessons: [],
  selectedLevel: null,
  lastActiveLessonId: null,
  genStage: 1,
  topicHint: "",
  loading: false,
  generating: false,
  loadedOnce: false,
};

async function loadLessons(container) {
  localState.loading = true;
  try {
    const stageParam =
      localState.stageFilter === "all" ? undefined : Number(localState.stageFilter);
    const res = await api.getLessons(stageParam);
    localState.lessons = res.lessons || [];
    localState.loadedOnce = true;
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    localState.loading = false;
    renderRoadmapView(container, { skipAutoLoad: true });
  }
}

export function renderRoadmapView(container, { skipAutoLoad = false, tabChanged = false } = {}) {
  const { today } = getState();
  if (!skipAutoLoad && (tabChanged || !localState.loadedOnce) && !localState.loading) {
    container.innerHTML = `<div class="loading-card">正在加载 32+ 节课程路线图...</div>`;
    loadLessons(container);
    return;
  }

  const activeLessonId = today?.lesson?.id || "";
  if (localState.selectedLevel === null || localState.lastActiveLessonId !== activeLessonId) {
    localState.selectedLevel = today?.session?.level || 1;
    localState.lastActiveLessonId = activeLessonId;
  }
  const activeLevel = localState.selectedLevel;

  const stageNames = {
    0: "Stage 0 · 音变与20核心句架 (14节)",
    1: "Stage 1 · 3个月日常生存场景 (15节+)",
    2: "Stage 2 · 6个月 TOPIK 3 叙事协商 (3节+)",
  };

  container.innerHTML = `
    <div class="card">
      <div class="card-header">
        <div>
          <h2 class="card-title">学习路线图与课程切换</h2>
          <p class="card-subtitle">内置 32 节阶梯课程（Stage 0 ×14 / Stage 1 ×15 / Stage 2 ×3），并支持 AI 生成新场景。</p>
        </div>
        <div class="btn-row">
          <label class="muted" for="roadmap-level-select">切换难度档位：</label>
          <select id="roadmap-level-select" class="select" style="width:auto;">
            <option value="1" ${activeLevel === 1 ? "selected" : ""}>L1 简短脚手架</option>
            <option value="2" ${activeLevel === 2 ? "selected" : ""}>L2 日常自然对话</option>
            <option value="3" ${activeLevel === 3 ? "selected" : ""}>L3 TOPIK 3 进阶追问</option>
          </select>
        </div>
      </div>

      <div class="btn-row" style="margin-bottom:14px;">
        <button type="button" class="btn btn-sm ${localState.stageFilter === "all" ? "btn-primary" : ""}" data-stage-tab="all">全部阶段</button>
        <button type="button" class="btn btn-sm ${localState.stageFilter === "0" ? "btn-primary" : ""}" data-stage-tab="0">Stage 0 (音变句架)</button>
        <button type="button" class="btn btn-sm ${localState.stageFilter === "1" ? "btn-primary" : ""}" data-stage-tab="1">Stage 1 (日常对话)</button>
        <button type="button" class="btn btn-sm ${localState.stageFilter === "2" ? "btn-primary" : ""}" data-stage-tab="2">Stage 2 (TOPIK 3)</button>
      </div>

      <div class="lesson-grid">
        ${localState.lessons
          .map((lesson) => {
            const isActive = lesson.id === activeLessonId;
            return `
              <div class="lesson-card ${isActive ? "active" : ""}">
                <div>
                  <div class="btn-row" style="justify-content:space-between; margin-bottom:6px;">
                    <span class="badge">${escapeHtml(lesson.id)}</span>
                    <span class="badge badge-neutral">Stage ${escapeHtml(lesson.stage)} · L${escapeHtml(lesson.level)}</span>
                  </div>
                  <strong>${escapeHtml(lesson.title_zh)}</strong>
                  <div class="ko-text" style="font-size:1rem; margin-top:2px;">${escapeHtml(lesson.title_ko)}</div>
                  <div class="muted" style="margin-top:6px;">${escapeHtml(stageNames[lesson.stage] || "")}</div>
                  ${lesson.phonetic_focus ? `<div class="muted">音变：${escapeHtml(lesson.phonetic_focus)}</div>` : ""}
                </div>
                <div class="btn-row">
                  <button type="button" class="btn btn-sm ${isActive ? "btn-success" : "btn-primary"}" data-select-lesson="${escapeHtml(lesson.id)}">
                    ${isActive ? "当前课程（进入跟读）" : "设为今日训练"}
                  </button>
                </div>
              </div>
            `;
          })
          .join("")}
      </div>
    </div>

    <div class="card">
      <div class="card-header">
        <div>
          <h3 class="card-title">AI 生成新场景课程</h3>
          <p class="card-subtitle">学完内置场景或想练习特定主题时，可由 DeepSeek 教练按 Stage 1 / Stage 2 标准生成新课。</p>
        </div>
      </div>

      <div class="form-grid">
        <div class="field">
          <label for="gen-stage">目标阶段</label>
          <select id="gen-stage" class="select">
            <option value="1" ${localState.genStage === 1 ? "selected" : ""}>Stage 1 · 日常生活场景</option>
            <option value="2" ${localState.genStage === 2 ? "selected" : ""}>Stage 2 · TOPIK 3 叙事/比较/协商</option>
          </select>
        </div>
        <div class="field">
          <label for="gen-topic-hint">场景主题提示（可选）</label>
          <input id="gen-topic-hint" class="input" type="text" placeholder="例如：在韩国理发店沟通发型 / 公司请假协商" value="${escapeHtml(localState.topicHint)}" />
        </div>
      </div>

      <div class="btn-row" style="margin-top:14px;">
        <button type="button" class="btn btn-primary" id="btn-generate-scene" ${localState.generating ? "disabled" : ""}>
          ${localState.generating ? "DeepSeek 生成中..." : "生成新课程并加入路线图"}
        </button>
      </div>
    </div>
  `;

  container.querySelector("#roadmap-level-select")?.addEventListener("change", (e) => {
    localState.selectedLevel = Number(e.target.value);
  });

  container.querySelectorAll("[data-stage-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      localState.stageFilter = btn.dataset.stageTab;
      loadLessons(container);
    });
  });

  container.querySelectorAll("[data-select-lesson]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const lessonId = btn.dataset.selectLesson;
      const levelSel = container.querySelector("#roadmap-level-select");
      const level = levelSel ? Number(levelSel.value) : activeLevel;
      try {
        await api.selectLesson(lessonId, level);
        localState.selectedLevel = level;
        localState.lastActiveLessonId = lessonId;
        await refreshToday();
        showToast(`已切换至课程 ${lessonId} (L${level})`, "success");
        setTab("shadow");
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  });

  container.querySelector("#gen-stage")?.addEventListener("change", (e) => {
    localState.genStage = Number(e.target.value);
  });

  container.querySelector("#gen-topic-hint")?.addEventListener("input", (e) => {
    localState.topicHint = e.target.value;
  });

  container.querySelector("#btn-generate-scene")?.addEventListener("click", async () => {
    localState.generating = true;
    renderRoadmapView(container, { skipAutoLoad: true });
    try {
      const created = await api.generateLesson(localState.genStage, localState.topicHint);
      localState.topicHint = "";
      showToast(`已生成新课程：${created.title_zh}`, "success");
      await loadLessons(container);
    } catch (err) {
      showToast(err.message, "error", 5000);
    } finally {
      localState.generating = false;
      renderRoadmapView(container, { skipAutoLoad: true });
    }
  });
}
