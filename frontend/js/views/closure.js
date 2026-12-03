/**
 * View: 4. 闭环重说 (Step 4 Same-Day Error Closure)
 */
import { api } from "/js/api.js";
import { WavRecorder, SpeechRecognizer, sharedPlayer } from "/js/audio.js";
import {
  getState,
  refreshToday,
  setTab,
  escapeHtml,
  categoryLabel,
  showToast,
} from "/js/state.js";

const localState = {
  draftText: "",
  draftAudioPath: null,
  recording: false,
  checking: false,
  lastFeedback: null,
};

const recorder = new WavRecorder();
const recognizer = new SpeechRecognizer();

export function renderClosureView(container) {
  const { today, settings } = getState();
  if (!today) {
    container.innerHTML = `<div class="loading-card">正在加载今日闭环队列...</div>`;
    return;
  }

  const queue = today.closure_queue || [];
  const session = today.session;
  const engine = settings?.asr_engine || "faster_whisper";

  if (queue.length === 0) {
    container.innerHTML = `
      <div class="card">
        <div class="card-header">
          <div>
            <h2 class="card-title">4. 当天错题闭环重说</h2>
            <p class="card-subtitle">同一天把实战暴露出的问题当场改对重说，真正关闭错误闭环。</p>
          </div>
          <span class="badge badge-success">今日闭环已清零</span>
        </div>

        <div class="alert alert-success">
          <strong>恭喜完成今日闭环！</strong>
          今天累计完成 <strong>${escapeHtml(today.closed_today_count)}</strong> 条纠错闭环，当前连续训练 <strong>${escapeHtml(today.streak_days)} 天</strong>。
        </div>

        ${
          localState.lastFeedback
            ? `<div class="alert alert-info" style="margin-top:12px;">
                最后一条闭环结果：${escapeHtml(localState.lastFeedback.feedback_zh || "已通过！")}
                ${localState.lastFeedback.corrected_ko ? `（<strong class="ko-text">${escapeHtml(localState.lastFeedback.corrected_ko)}</strong>）` : ""}
              </div>`
            : ""
        }

        <div class="btn-row" style="margin-top:16px;">
          <button type="button" class="btn btn-primary" id="btn-closure-to-today">返回今日训练总览</button>
          <button type="button" class="btn" id="btn-closure-to-errors">查看错题本</button>
        </div>
      </div>
    `;

    container.querySelector("#btn-closure-to-today")?.addEventListener("click", () => setTab("today"));
    container.querySelector("#btn-closure-to-errors")?.addEventListener("click", () => setTab("errors"));
    return;
  }

  const item = queue[0];

  container.innerHTML = `
    <div class="card">
      <div class="card-header">
        <div>
          <div class="btn-row" style="margin-bottom:6px;">
            <span class="badge badge-warn">今日剩余待闭环：${queue.length} 条</span>
            <span class="badge badge-neutral">${escapeHtml(categoryLabel(item.category))} · ${escapeHtml(item.grammar_tag)}</span>
          </div>
          <h2 class="card-title">4. 当天错题闭环重说</h2>
          <p class="card-subtitle">请根据根因和最小修正，重新完整说出这句韩语并验证通过。</p>
        </div>
        <button type="button" class="btn btn-sm" id="btn-closure-listen">听目标标准音</button>
      </div>

      <div class="chunk-item" style="margin-bottom:14px;">
        <div><strong>重说情景提示：</strong>${escapeHtml(item.retest_prompt_zh)}</div>
        <div class="muted" style="margin-top:6px;">实战原话：${escapeHtml(item.user_said)}</div>
        <div style="margin-top:4px;">根因分析：${escapeHtml(item.root_cause)}</div>
        <div style="margin-top:6px;">最小修正：<strong class="ko-text issue-fix">${escapeHtml(item.minimal_fix_ko)}</strong></div>
        ${item.natural_ko ? `<div class="muted" style="margin-top:4px;">地道升级：<span class="ko-text">${escapeHtml(item.natural_ko)}</span></div>` : ""}
      </div>

      <div class="field" style="margin-bottom:12px;">
        <label for="closure-input">你的重说韩语（语音识别后可编辑，或直接手动输入）</label>
        <textarea id="closure-input" class="textarea" rows="2" placeholder="请重说修正后的韩语...">${escapeHtml(localState.draftText)}</textarea>
      </div>

      <div class="btn-row">
        <button type="button" class="btn btn-mic ${localState.recording ? "recording" : ""}" id="btn-closure-mic" ${localState.checking ? "disabled" : ""}>
          ${localState.recording ? "⏹ 停止录音并识别" : `🎙 语音重说 (${escapeHtml(engine)})`}
        </button>
        <button type="button" class="btn btn-primary" id="btn-closure-check" ${localState.checking ? "disabled" : ""}>
          ${localState.checking ? "AI 验证中..." : "提交闭环验证"}
        </button>
        <button type="button" class="btn btn-success btn-sm" id="btn-closure-self-pass" ${localState.checking ? "disabled" : ""}>
          手动确认已读对 (Good)
        </button>
      </div>

      ${
        localState.lastFeedback && !localState.lastFeedback.passed
          ? `
        <div class="alert alert-warn" style="margin-top:14px;">
          <strong>还需要再试一次：</strong>${escapeHtml(localState.lastFeedback.feedback_zh || "表达仍有一点偏差，请对照最小修正再重说一遍。")}
        </div>`
          : ""
      }
    </div>
  `;

  const inputEl = container.querySelector("#closure-input");
  inputEl?.addEventListener("input", (e) => {
    localState.draftText = e.target.value;
  });

  container.querySelector("#btn-closure-listen")?.addEventListener("click", async () => {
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

  container.querySelector("#btn-closure-mic")?.addEventListener("click", async () => {
    if (localState.recording) {
      localState.recording = false;
      if (engine === "web_speech") {
        recognizer.stop();
        renderClosureView(container);
        return;
      }
      try {
        const rec = await recorder.stop();
        renderClosureView(container);
        if (rec && rec.blob) {
          const asr = await api.submitAsr({
            blob: rec.blob,
            lessonId: item.lesson_id,
            initialPrompt: item.minimal_fix_ko || "",
            transcript: localState.draftText,
            engine,
          });
          if (asr.warning) showToast(asr.warning, "error", 5000);
          localState.draftText = asr.text || localState.draftText;
          localState.draftAudioPath = asr.audio_url || asr.audio_path || null;
          renderClosureView(container);
        }
      } catch (err) {
        showToast(err.message, "error", 4500);
        renderClosureView(container);
      }
      return;
    }

    if (engine === "manual") {
      showToast("当前为手动输入模式，请在文本框直接输入韩语。", "info");
      inputEl?.focus();
      return;
    }

    if (engine === "web_speech") {
      localState.recording = true;
      renderClosureView(container);
      const ok = recognizer.start({
        onInterim: (text) => {
          localState.draftText = text;
          const el = container.querySelector("#closure-input");
          if (el) el.value = text;
        },
        onFinal: (text) => {
          localState.draftText = text;
        },
        onError: (err) => {
          localState.recording = false;
          showToast(err.message, "error");
          renderClosureView(container);
        },
        onEnd: () => {
          localState.recording = false;
          renderClosureView(container);
        },
      });
      if (!ok) {
        localState.recording = false;
        renderClosureView(container);
      }
      return;
    }

    try {
      await recorder.start();
      localState.recording = true;
      renderClosureView(container);
    } catch (err) {
      localState.recording = false;
      showToast(err.message, "error", 5500);
    }
  });

  const submitClosure = async (ratingOverride = null) => {
    const text = (localState.draftText || "").trim();
    if (!ratingOverride && !text) {
      showToast("请先录音或输入重说内容。", "error");
      return;
    }
    localState.checking = true;
    renderClosureView(container);
    try {
      const res = await api.checkRetest({
        errorId: item.id,
        userText: text || item.minimal_fix_ko,
        userAudioPath: localState.draftAudioPath,
        mode: "closure",
        rating: ratingOverride,
        sessionId: session.id,
      });
      localState.lastFeedback = res;
      if (res.passed) {
        localState.draftText = "";
        localState.draftAudioPath = null;
        showToast("该错题已完成今日闭环！", "success");
      }
      await refreshToday();
    } catch (err) {
      showToast(err.message, "error", 5000);
    } finally {
      localState.checking = false;
      renderClosureView(container);
    }
  };

  container.querySelector("#btn-closure-check")?.addEventListener("click", () => submitClosure(null));
  container.querySelector("#btn-closure-self-pass")?.addEventListener("click", () => submitClosure("good"));
}
