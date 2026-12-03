/**
 * View: 1. 间隔复测 (Step 1 Interleaved Retest)
 */
import { api } from "/js/api.js";
import { WavRecorder, SpeechRecognizer, sharedPlayer } from "/js/audio.js";
import {
  getState,
  refreshToday,
  setTab,
  escapeHtml,
  categoryLabel,
  statusLabel,
  RATING_LABELS,
  showToast,
} from "/js/state.js";

const localState = {
  index: 0,
  userText: "",
  userAudioPath: null,
  revealed: false,
  lastResult: null,
  recording: false,
  spaceHeld: false,
  startedBySpace: false,
  keyBound: false,
};

const recorder = new WavRecorder();
const recognizer = new SpeechRecognizer();

export function renderRetestView(container) {
  const { today, settings } = getState();
  if (!today) {
    container.innerHTML = `<div class="loading-card">正在加载复测队列...</div>`;
    return;
  }

  const queue = today.retest_queue || [];
  const session = today.session;

  if (queue.length === 0) {
    container.innerHTML = `
      <div class="card">
        <div class="card-header">
          <div>
            <h2 class="card-title">1. 跨课程交错间隔复测</h2>
            <p class="card-subtitle">优先抽测不同课程与不同错误类别的到期错题，打破“单课短期记忆幻觉”。</p>
          </div>
          <span class="badge badge-success">队列已清空</span>
        </div>
        <div class="alert alert-success">
          当前没有到期的复测错题！可以直接标记“步骤 1 已完成”，进入步骤 2 微素材跟读。
        </div>
        ${
          localState.lastResult
            ? `
          <div class="alert alert-info" style="margin-top:12px;">
            <div>
              <strong>上一题复测结果：${localState.lastResult.passed ? "通过" : "未通过"}</strong>
              <span class="badge badge-neutral" style="margin-left:6px;">评级：${escapeHtml(RATING_LABELS[localState.lastResult.rating] || localState.lastResult.rating)}</span>
            </div>
            ${localState.lastResult.feedback_zh ? `<div style="margin-top:6px;">${escapeHtml(localState.lastResult.feedback_zh)}</div>` : ""}
            ${localState.lastResult.corrected_ko ? `<div style="margin-top:4px;">参考韩语：<strong class="ko-text">${escapeHtml(localState.lastResult.corrected_ko)}</strong></div>` : ""}
          </div>`
            : ""
        }
        <div class="btn-row" style="margin-top:16px;">
          ${
            !session.step_retest_done
              ? `<button type="button" class="btn btn-success" id="btn-retest-complete">标记复测完成</button>`
              : ""
          }
          <button type="button" class="btn btn-primary" id="btn-go-shadow">前往步骤 2：微素材跟读</button>
        </div>
      </div>
    `;

    container.querySelector("#btn-retest-complete")?.addEventListener("click", async () => {
      try {
        await api.completeRetest(session.id);
        await refreshToday();
        showToast("已完成步骤 1：间隔复测", "success");
      } catch (err) {
        showToast(err.message, "error");
      }
    });
    container.querySelector("#btn-go-shadow")?.addEventListener("click", () => setTab("shadow"));
    return;
  }

  if (localState.index >= queue.length) {
    localState.index = 0;
  }
  const item = queue[localState.index];
  const engine = settings?.asr_engine || "faster_whisper";

  container.innerHTML = `
    <div class="card">
      <div class="card-header">
        <div>
          <div class="btn-row" style="margin-bottom:6px;">
            <span class="badge">第 ${localState.index + 1} / ${queue.length} 题</span>
            <span class="badge badge-neutral">课程 ${escapeHtml(item.lesson_id)}</span>
            <span class="badge badge-warn">${escapeHtml(categoryLabel(item.category))} · ${escapeHtml(item.grammar_tag)}</span>
            <span class="badge badge-neutral">${escapeHtml(statusLabel(item.status))}（连对 ${escapeHtml(item.consecutive_passes)} 次）</span>
          </div>
          <h2 class="card-title">1. 跨课程交错间隔复测</h2>
          <p class="card-subtitle">看到中文提示后直接用韩语说出（支持按住空格键或点击录音，也可手动输入/修正）。</p>
        </div>
        <button type="button" class="btn btn-sm" id="btn-blind-listen">盲听目标读音</button>
      </div>

      <div class="alert alert-info" style="margin-bottom:14px;">
        <strong>复测提示：</strong>${escapeHtml(item.retest_prompt_zh)}
      </div>

      <div class="field" style="margin-bottom:12px;">
        <label for="retest-user-input">你的韩语表达（可语音识别后微调，或直接手输）</label>
        <textarea id="retest-user-input" class="textarea" rows="2" placeholder="请说出或输入韩语回答...">${escapeHtml(localState.userText)}</textarea>
      </div>

      <div class="btn-row" style="margin-bottom:14px;">
        <button type="button" class="btn btn-mic ${localState.recording ? "recording" : ""}" id="btn-retest-mic">
          ${localState.recording ? "停止录音并识别" : `语音作答 (${escapeHtml(engine)})`}
        </button>
        <span class="muted">提示：焦点不在输入框时，可按住 <strong>空格键 (Space)</strong> 说话，松开结束</span>
      </div>

      <div class="btn-row">
        <button type="button" class="btn btn-primary" id="btn-retest-ai-check">AI 智能判定</button>
        <button type="button" class="btn" id="btn-retest-reveal">${localState.revealed ? "隐藏参考答案" : "查看答案与自评"}</button>
        ${
          queue.length > 1
            ? `<button type="button" class="btn" id="btn-retest-skip">换下一题</button>`
            : ""
        }
      </div>

      ${
        localState.revealed
          ? `
        <div class="divider"></div>
        <div class="chunk-item">
          <div><strong>上次原话：</strong><span class="muted">${escapeHtml(item.user_said)}</span></div>
          <div style="margin-top:4px;"><strong>根因分析：</strong>${escapeHtml(item.root_cause)}</div>
          <div style="margin-top:6px;"><strong>最小修正：</strong><span class="ko-text issue-fix">${escapeHtml(item.minimal_fix_ko)}</span></div>
          ${item.natural_ko ? `<div style="margin-top:4px;"><strong>更地道表达：</strong><span class="ko-text">${escapeHtml(item.natural_ko)}</span></div>` : ""}
          <div class="btn-row" style="margin-top:10px;">
            <button type="button" class="btn btn-sm" id="btn-play-fix-tts">听标准修正音</button>
            ${
              item.user_audio_path
                ? `<button type="button" class="btn btn-sm" id="btn-play-old-recording">回放原录音</button>`
                : ""
            }
          </div>
          <div class="divider"></div>
          <div class="muted" style="margin-bottom:8px;">手动自评（不消耗 AI 调用，直接按 SM-2 更新间隔）：</div>
          <div class="btn-row">
            <button type="button" class="btn btn-danger btn-sm" data-rate="again">${RATING_LABELS.again}</button>
            <button type="button" class="btn btn-warn btn-sm" data-rate="hard">${RATING_LABELS.hard}</button>
            <button type="button" class="btn btn-success btn-sm" data-rate="good">${RATING_LABELS.good}</button>
            <button type="button" class="btn btn-primary btn-sm" data-rate="easy">${RATING_LABELS.easy}</button>
          </div>
        </div>`
          : ""
      }

      ${
        localState.lastResult
          ? `
        <div class="divider"></div>
        <div class="alert ${localState.lastResult.passed ? "alert-success" : "alert-warn"}">
          <div>
            <strong>${localState.lastResult.passed ? "复测通过" : "暂未通过"}</strong>
            <span class="badge badge-neutral" style="margin-left:6px;">评级：${escapeHtml(RATING_LABELS[localState.lastResult.rating] || localState.lastResult.rating)}</span>
            <span class="badge badge-neutral" style="margin-left:6px;">当前状态：${escapeHtml(statusLabel(localState.lastResult.error_item?.status))}</span>
          </div>
          ${localState.lastResult.feedback_zh ? `<div style="margin-top:6px;">${escapeHtml(localState.lastResult.feedback_zh)}</div>` : ""}
          ${localState.lastResult.corrected_ko ? `<div style="margin-top:4px;">参考韩语：<strong class="ko-text">${escapeHtml(localState.lastResult.corrected_ko)}</strong></div>` : ""}
          ${
            localState.lastResult.error_item?.next_review_at
              ? `<div class="muted" style="margin-top:4px;">下次复习时间：${escapeHtml(localState.lastResult.error_item.next_review_at.slice(0, 10))}</div>`
              : ""
          }
          <div class="btn-row" style="margin-top:10px;">
            <button type="button" class="btn btn-primary btn-sm" id="btn-retest-next-after-res">继续下一题 / 刷新队列</button>
          </div>
        </div>`
          : ""
      }
    </div>
  `;

  const inputEl = container.querySelector("#retest-user-input");
  inputEl?.addEventListener("input", (e) => {
    localState.userText = e.target.value;
  });

  const stopAndTranscribe = async () => {
    if (!localState.recording) return;
    localState.recording = false;

    if (engine === "web_speech") {
      recognizer.stop();
      renderRetestView(container);
      return;
    }

    try {
      const rec = await recorder.stop();
      renderRetestView(container);
      if (rec && rec.blob) {
        const res = await api.submitAsr({
          blob: rec.blob,
          lessonId: item.lesson_id,
          initialPrompt: item.minimal_fix_ko || "",
          transcript: localState.userText,
          engine,
        });
        if (res.warning) {
          showToast(res.warning, "error", 5000);
        }
        localState.userText = res.text || localState.userText;
        localState.userAudioPath = res.audio_url || res.audio_path || null;
        renderRetestView(container);
      }
    } catch (err) {
      showToast(err.message, "error", 4500);
      renderRetestView(container);
    }
  };

  const startCapture = async () => {
    if (localState.recording) return;
    if (engine === "manual") {
      showToast("当前识别模式为手动输入，请直接在文本框填写韩语。", "info");
      inputEl?.focus();
      return;
    }

    if (engine === "web_speech") {
      localState.recording = true;
      renderRetestView(container);
      const started = recognizer.start({
        onInterim: (text) => {
          localState.userText = text;
          const el = container.querySelector("#retest-user-input");
          if (el) el.value = text;
        },
        onFinal: async (text) => {
          localState.userText = text;
          try {
            await api.submitAsr({
              lessonId: item.lesson_id,
              transcript: text,
              engine: "web_speech",
            });
          } catch {
            // non-fatal
          }
        },
        onError: (err) => {
          localState.recording = false;
          showToast(err.message, "error");
          renderRetestView(container);
        },
        onEnd: () => {
          localState.recording = false;
          renderRetestView(container);
        },
      });
      if (!started) {
        localState.recording = false;
        renderRetestView(container);
      }
      return;
    }

    try {
      await recorder.start();
      if (localState.startedBySpace && !localState.spaceHeld) {
        localState.startedBySpace = false;
        recorder.cancel();
        localState.recording = false;
        renderRetestView(container);
        return;
      }
      localState.startedBySpace = false;
      localState.recording = true;
      renderRetestView(container);
    } catch (err) {
      localState.startedBySpace = false;
      localState.recording = false;
      showToast(err.message, "error", 5500);
      renderRetestView(container);
    }
  };

  container.querySelector("#btn-retest-mic")?.addEventListener("click", () => {
    if (localState.recording) {
      stopAndTranscribe();
    } else {
      startCapture();
    }
  });

  if (!localState.keyBound) {
    localState.keyBound = true;
    window.addEventListener("keydown", (e) => {
      if (getState().activeTab !== "retest") return;
      const tag = (document.activeElement?.tagName || "").toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select") return;
      if (e.code === "Space" && !e.repeat && !localState.spaceHeld) {
        e.preventDefault();
        localState.spaceHeld = true;
        localState.startedBySpace = true;
        const micBtn = document.querySelector("#btn-retest-mic");
        if (micBtn && !localState.recording) micBtn.click();
      }
    });
    window.addEventListener("keyup", (e) => {
      if (e.code === "Space" && localState.spaceHeld) {
        localState.spaceHeld = false;
        if (getState().activeTab !== "retest") return;
        const micBtn = document.querySelector("#btn-retest-mic");
        if (micBtn && localState.recording) micBtn.click();
      }
    });
  }

  container.querySelector("#btn-blind-listen")?.addEventListener("click", async () => {
    try {
      const tts = await api.synthesizeTts(
        item.minimal_fix_ko || item.natural_ko,
        settings?.tts_voice,
        settings?.tts_rate
      );
      await sharedPlayer.playUrl(tts.audio_url);
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  container.querySelector("#btn-retest-reveal")?.addEventListener("click", () => {
    localState.revealed = !localState.revealed;
    renderRetestView(container);
  });

  container.querySelector("#btn-play-fix-tts")?.addEventListener("click", async () => {
    try {
      const tts = await api.synthesizeTts(
        item.minimal_fix_ko || item.natural_ko,
        settings?.tts_voice,
        settings?.tts_rate
      );
      await sharedPlayer.playUrl(tts.audio_url);
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  container.querySelector("#btn-play-old-recording")?.addEventListener("click", async () => {
    try {
      await sharedPlayer.playUrl(item.user_audio_path);
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  container.querySelector("#btn-retest-ai-check")?.addEventListener("click", async (e) => {
    const text = (localState.userText || "").trim();
    if (!text) {
      showToast("请先录音或输入你的韩语回答。", "error");
      return;
    }
    const btn = e.currentTarget;
    btn.disabled = true;
    btn.textContent = "AI 判定中...";
    try {
      const res = await api.checkRetest({
        errorId: item.id,
        userText: text,
        userAudioPath: localState.userAudioPath,
        mode: "retest",
        rating: null,
        sessionId: session.id,
      });
      localState.lastResult = res;
      if (res.passed) {
        localState.userText = "";
        localState.userAudioPath = null;
        localState.revealed = false;
      } else {
        localState.revealed = true;
      }
      await refreshToday();
    } catch (err) {
      showToast(err.message, "error", 5000);
      btn.disabled = false;
      btn.textContent = "AI 智能判定";
    }
  });

  container.querySelectorAll("[data-rate]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const rating = btn.dataset.rate;
      try {
        const res = await api.checkRetest({
          errorId: item.id,
          userText: localState.userText || item.minimal_fix_ko,
          userAudioPath: localState.userAudioPath,
          mode: "retest",
          rating,
          sessionId: session.id,
        });
        localState.lastResult = res;
        if (res.passed) {
          localState.userText = "";
          localState.userAudioPath = null;
          localState.revealed = false;
        }
        await refreshToday();
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  });

  const advanceQueue = async () => {
    localState.userText = "";
    localState.userAudioPath = null;
    localState.revealed = false;
    localState.lastResult = null;
    await refreshToday();
  };

  container.querySelector("#btn-retest-next-after-res")?.addEventListener("click", advanceQueue);
  container.querySelector("#btn-retest-skip")?.addEventListener("click", () => {
    localState.index = (localState.index + 1) % queue.length;
    localState.userText = "";
    localState.userAudioPath = null;
    localState.revealed = false;
    localState.lastResult = null;
    renderRetestView(container);
  });
}
