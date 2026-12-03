/**
 * View: 3. 角色实战 (Step 3 AI Roleplay & 3-Column Elaborated Error Attribution)
 */
import { api } from "/js/api.js";
import { WavRecorder, SpeechRecognizer, sharedPlayer } from "/js/audio.js";
import {
  getState,
  refreshToday,
  setTab,
  escapeHtml,
  calibrationSummaryText,
  renderAttributionCardHtml,
  showToast,
} from "/js/state.js";

const localState = {
  loadedSessionId: null,
  turns: [],
  simplerByTurn: new Map(),
  showPhonetics: new Set(),
  showZh: new Set(),
  showSimpler: new Set(),
  simplerMode: false,
  draftText: "",
  draftAudioPath: null,
  recording: false,
  sending: false,
  starting: false,
};

const recorder = new WavRecorder();
const recognizer = new SpeechRecognizer();

function parseIssues(feedbackJson) {
  if (!feedbackJson) return [];
  if (Array.isArray(feedbackJson)) return feedbackJson;
  if (typeof feedbackJson === "string") {
    try {
      const parsed = JSON.parse(feedbackJson);
      return Array.isArray(parsed) ? parsed : parsed.user_issues || [];
    } catch {
      return [];
    }
  }
  if (Array.isArray(feedbackJson.user_issues)) {
    return feedbackJson.user_issues;
  }
  return [];
}

async function ensureRoleplayStarted(container, force = false) {
  const { today } = getState();
  if (!today || localState.starting) return;
  const session = today.session;
  if (!force && localState.loadedSessionId === session.id && localState.turns.length > 0) {
    return;
  }

  localState.starting = true;
  try {
    const res = await api.startRoleplay({
      lessonId: today.lesson.id,
      level: session.level,
      date: today.date,
    });
    localState.loadedSessionId = res.session.id;
    localState.turns = res.turns || [];
    localState.simplerByTurn.clear();
  } catch (err) {
    showToast(err.message, "error", 5000);
  } finally {
    localState.starting = false;
    renderRoleplayView(container, { skipAutoStart: true });
  }
}

export function renderRoleplayView(container, { skipAutoStart = false } = {}) {
  const { today, settings } = getState();
  if (!today) {
    container.innerHTML = `<div class="loading-card">正在加载角色实战...</div>`;
    return;
  }

  const { session, lesson, calibration } = today;
  const rp = lesson.roleplay_prompt || {};
  const engine = settings?.asr_engine || "faster_whisper";

  if (
    !skipAutoStart &&
    (localState.loadedSessionId !== session.id || localState.turns.length === 0)
  ) {
    container.innerHTML = `<div class="loading-card">正在初始化对话场景...</div>`;
    ensureRoleplayStarted(container);
    return;
  }

  container.innerHTML = `
    <div class="card">
      <div class="card-header">
        <div>
          <div class="btn-row" style="margin-bottom:6px;">
            <span class="badge">L${escapeHtml(session.level)}</span>
            <span class="badge badge-neutral">AI 角色：${escapeHtml(rp.ai_role || "韩国朋友")}</span>
            <span class="badge badge-neutral">你的角色：${escapeHtml(rp.user_role || "学习者")}</span>
            <span class="calibration-badge zone-${escapeHtml(calibration?.zone || "warming_up")}">
              ${escapeHtml(calibrationSummaryText(calibration))}
            </span>
          </div>
          <h2 class="card-title">3. 角色实战 · ${escapeHtml(lesson.title_zh)}</h2>
          <p class="card-subtitle">场景：${escapeHtml(rp.scenario_zh || "")} ｜ 目标：${escapeHtml(rp.goal_zh || "")}</p>
        </div>
        <button type="button" class="btn btn-success" id="btn-finish-roleplay">进入闭环重说</button>
      </div>

      ${
        rp.key_vocab && rp.key_vocab.length > 0
          ? `<div class="btn-row" style="margin-bottom:12px;">
              <span class="muted">核心词汇提示：</span>
              ${rp.key_vocab.map((v) => `<span class="badge badge-neutral ko-text" style="font-size:0.82rem;">${escapeHtml(v)}</span>`).join("")}
            </div>`
          : ""
      }

      <div class="chat-thread" id="roleplay-chat-thread">
        ${localState.turns
          .map((turn, idx) => {
            const turnKey = String(turn.id ?? idx);
            if (turn.role === "assistant") {
              const phonVisible = localState.showPhonetics.has(turnKey);
              const zhVisible = localState.showZh.has(turnKey);
              const simplerVisible = localState.showSimpler.has(turnKey);
              const simplerKo =
                turn.simpler_ko || localState.simplerByTurn.get(turnKey) || "";

              return `
                <div class="chat-bubble assistant">
                  <div class="muted" style="margin-bottom:4px;">${escapeHtml(rp.ai_role || "AI 教练")}</div>
                  <div class="ko-lg">${escapeHtml(turn.text_ko)}</div>
                  ${
                    phonVisible
                      ? `<div class="phonetic-read" style="margin-top:4px;">音变读法：[${escapeHtml(turn.pronunciation_ko || turn.text_ko)}]</div>`
                      : ""
                  }
                  ${
                    zhVisible && turn.text_zh
                      ? `<div style="margin-top:6px; color:var(--text-muted);">${escapeHtml(turn.text_zh)}</div>`
                      : ""
                  }
                  ${
                    simplerVisible && simplerKo
                      ? `<div class="alert alert-info" style="margin-top:8px;">更简单韩语：<strong class="ko-text">${escapeHtml(simplerKo)}</strong></div>`
                      : ""
                  }
                  <div class="btn-row" style="margin-top:10px;">
                    <button type="button" class="btn btn-sm" data-rp-tts="${escapeHtml(turn.text_ko)}" data-rate="0.85x">慢速重听 (0.85x)</button>
                    <button type="button" class="btn btn-sm" data-rp-tts="${escapeHtml(turn.text_ko)}" data-rate="${escapeHtml(settings?.tts_rate || "1.0x")}">原速播放</button>
                    <button type="button" class="btn btn-sm" data-toggle-phon="${escapeHtml(turnKey)}" data-ko="${escapeHtml(turn.text_ko)}">
                      ${phonVisible ? "隐藏音变" : "显示音变"}
                    </button>
                    <button type="button" class="btn btn-sm" data-toggle-zh="${escapeHtml(turnKey)}">
                      ${zhVisible ? "收起中文" : "展开中文"}
                    </button>
                    <button type="button" class="btn btn-sm" data-toggle-simpler="${escapeHtml(turnKey)}">
                      换更简单韩语
                    </button>
                  </div>
                </div>
              `;
            }

            const issues = parseIssues(turn.feedback_json);
            const scorePct =
              turn.success_score !== null && turn.success_score !== undefined
                ? `${Math.round(turn.success_score * 100)}%`
                : null;

            return `
              <div class="chat-bubble user">
                <div class="btn-row" style="justify-content:space-between; margin-bottom:4px;">
                  <span class="muted">${escapeHtml(rp.user_role || "我")}</span>
                  <div class="btn-row">
                    ${
                      scorePct
                        ? `<span class="badge ${turn.success_score >= 0.72 ? "badge-success" : "badge-warn"}">本轮达成度 ${scorePct}</span>`
                        : ""
                    }
                    ${
                      turn.audio_path
                        ? `<button type="button" class="btn btn-sm" data-play-user-audio="${escapeHtml(turn.audio_path)}">回放录音</button>`
                        : ""
                    }
                  </div>
                </div>
                <div class="ko-lg">${escapeHtml(turn.text_ko)}</div>
                ${
                  issues.length > 0
                    ? renderAttributionCardHtml(issues)
                    : `<div class="muted" style="margin-top:6px;">本轮未检测到明显错因，继续保持！</div>`
                }
              </div>
            `;
          })
          .join("")}
      </div>

      <div class="divider"></div>
      <div class="field" style="margin-bottom:10px;">
        <label for="roleplay-input">轮到你回应（支持录音识别或手动输入/修正）</label>
        <textarea id="roleplay-input" class="textarea" rows="2" placeholder="输入或说出你的韩语回应...">${escapeHtml(localState.draftText)}</textarea>
      </div>

      <div class="btn-row" style="justify-content:space-between;">
        <div class="btn-row">
          <button type="button" class="btn btn-mic ${localState.recording ? "recording" : ""}" id="btn-rp-mic" ${localState.sending ? "disabled" : ""}>
            ${localState.recording ? "⏹ 停止录音并识别" : `🎙 语音输入 (${escapeHtml(engine)})`}
          </button>
          <label class="btn btn-sm" style="cursor:pointer;">
            <input type="checkbox" id="chk-simpler-mode" ${localState.simplerMode ? "checked" : ""} />
            下一轮用更简单韩语
          </label>
        </div>
        <button type="button" class="btn btn-primary" id="btn-rp-send" ${localState.sending ? "disabled" : ""}>
          ${localState.sending ? "AI 分析归因中..." : "发送回合"}
        </button>
      </div>
    </div>
  `;

  const threadEl = container.querySelector("#roleplay-chat-thread");
  if (threadEl) {
    threadEl.scrollTop = threadEl.scrollHeight;
  }

  const inputEl = container.querySelector("#roleplay-input");
  inputEl?.addEventListener("input", (e) => {
    localState.draftText = e.target.value;
  });

  container.querySelector("#chk-simpler-mode")?.addEventListener("change", (e) => {
    localState.simplerMode = e.target.checked;
  });

  container.querySelectorAll("[data-rp-tts]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const text = btn.dataset.rpTts;
      const rate = btn.dataset.rate || "1.0x";
      btn.disabled = true;
      try {
        const tts = await api.synthesizeTts(text, settings?.tts_voice, rate);
        await sharedPlayer.playUrl(tts.audio_url);
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        btn.disabled = false;
      }
    });
  });

  container.querySelectorAll("[data-toggle-phon]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const key = btn.dataset.togglePhon;
      if (localState.showPhonetics.has(key)) {
        localState.showPhonetics.delete(key);
        renderRoleplayView(container, { skipAutoStart: true });
        return;
      }
      localState.showPhonetics.add(key);
      const turn = localState.turns.find((t, idx) => String(t.id ?? idx) === key);
      if (turn && !turn.pronunciation_ko) {
        try {
          const p = await api.analyzePhonetics(btn.dataset.ko);
          turn.pronunciation_ko = p.pronounced;
        } catch {
          // ignore fallback
        }
      }
      renderRoleplayView(container, { skipAutoStart: true });
    });
  });

  container.querySelectorAll("[data-toggle-zh]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.dataset.toggleZh;
      if (localState.showZh.has(key)) localState.showZh.delete(key);
      else localState.showZh.add(key);
      renderRoleplayView(container, { skipAutoStart: true });
    });
  });

  container.querySelectorAll("[data-toggle-simpler]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.dataset.toggleSimpler;
      localState.simplerMode = true;
      const turn = localState.turns.find((t, idx) => String(t.id ?? idx) === key);
      const simplerKo = turn?.simpler_ko || localState.simplerByTurn.get(key);
      if (simplerKo) {
        if (localState.showSimpler.has(key)) localState.showSimpler.delete(key);
        else localState.showSimpler.add(key);
      } else {
        showToast("已开启更简单韩语模式，下一轮 AI 将放慢并简化用词。", "info");
      }
      renderRoleplayView(container, { skipAutoStart: true });
    });
  });

  container.querySelectorAll("[data-play-user-audio]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        await sharedPlayer.playUrl(btn.dataset.playUserAudio);
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  });

  container.querySelector("#btn-rp-mic")?.addEventListener("click", async () => {
    if (localState.recording) {
      localState.recording = false;
      if (engine === "web_speech") {
        recognizer.stop();
        renderRoleplayView(container, { skipAutoStart: true });
        return;
      }
      try {
        const rec = await recorder.stop();
        renderRoleplayView(container, { skipAutoStart: true });
        if (rec && rec.blob) {
          const asr = await api.submitAsr({
            blob: rec.blob,
            lessonId: lesson.id,
            initialPrompt: (rp.key_vocab || []).join(", "),
            transcript: localState.draftText,
            engine,
          });
          if (asr.warning) showToast(asr.warning, "error", 5000);
          localState.draftText = asr.text || localState.draftText;
          localState.draftAudioPath = asr.audio_url || asr.audio_path || null;
          renderRoleplayView(container, { skipAutoStart: true });
        }
      } catch (err) {
        showToast(err.message, "error", 4500);
        renderRoleplayView(container, { skipAutoStart: true });
      }
      return;
    }

    if (engine === "manual") {
      showToast("当前为手动输入模式，请在下方输入框填写韩语。", "info");
      inputEl?.focus();
      return;
    }

    if (engine === "web_speech") {
      localState.recording = true;
      renderRoleplayView(container, { skipAutoStart: true });
      const ok = recognizer.start({
        onInterim: (text) => {
          localState.draftText = text;
          const el = container.querySelector("#roleplay-input");
          if (el) el.value = text;
        },
        onFinal: async (text) => {
          localState.draftText = text;
          try {
            await api.submitAsr({
              lessonId: lesson.id,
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
          renderRoleplayView(container, { skipAutoStart: true });
        },
        onEnd: () => {
          localState.recording = false;
          renderRoleplayView(container, { skipAutoStart: true });
        },
      });
      if (!ok) {
        localState.recording = false;
        renderRoleplayView(container, { skipAutoStart: true });
      }
      return;
    }

    try {
      await recorder.start();
      localState.recording = true;
      renderRoleplayView(container, { skipAutoStart: true });
    } catch (err) {
      localState.recording = false;
      showToast(err.message, "error", 5500);
    }
  });

  container.querySelector("#btn-rp-send")?.addEventListener("click", async () => {
    const text = (localState.draftText || "").trim();
    if (!text) {
      showToast("请先输入或说出你的韩语回应。", "error");
      return;
    }
    localState.sending = true;
    renderRoleplayView(container, { skipAutoStart: true });

    try {
      const res = await api.sendRoleplayTurn({
        sessionId: session.id,
        userText: text,
        userAudioPath: localState.draftAudioPath,
        simplerMode: localState.simplerMode,
      });
      localState.draftText = "";
      localState.draftAudioPath = null;
      if (res.user_turn) localState.turns.push(res.user_turn);
      if (res.assistant_turn) {
        const key = String(res.assistant_turn.id ?? localState.turns.length);
        if (res.assistant_turn.simpler_ko) {
          localState.simplerByTurn.set(key, res.assistant_turn.simpler_ko);
        }
        localState.turns.push(res.assistant_turn);
      }
      await refreshToday();
      const createdCount = (res.created_errors || []).length;
      if (createdCount > 0) {
        showToast(`已记录 ${createdCount} 条错因到今日闭环队列`, "info");
      }
    } catch (err) {
      showToast(err.message, "error", 5500);
    } finally {
      localState.sending = false;
      renderRoleplayView(container, { skipAutoStart: true });
    }
  });

  container.querySelector("#btn-finish-roleplay")?.addEventListener("click", async () => {
    try {
      await api.completeRoleplay(session.id);
      await refreshToday();
      setTab("closure");
    } catch (err) {
      showToast(err.message, "error");
    }
  });
}
