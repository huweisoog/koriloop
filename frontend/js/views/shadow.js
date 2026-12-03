/**
 * View: 2. 微素材跟读 (Step 2 Shadowing & A/B Playback)
 */
import { api } from "/js/api.js";
import { WavRecorder, sharedPlayer } from "/js/audio.js";
import {
  getState,
  refreshToday,
  setTab,
  escapeHtml,
  showToast,
} from "/js/state.js";

const localState = {
  rate: null,
  lastLessonId: null,
  ttsCache: new Map(),
  userRecordings: new Map(), // `${lessonId}:chunk_${idx}` -> { localUrl, serverUrl, transcript }
  recordingKey: null,
  abStatus: new Map(),
};

const recorder = new WavRecorder();

function cacheKey(text, voice, rate) {
  return `${text}__${voice || ""}__${rate}`;
}

async function ensureTtsUrl(text, voice, rate) {
  const key = cacheKey(text, voice, rate);
  if (localState.ttsCache.has(key)) {
    return localState.ttsCache.get(key);
  }
  const res = await api.synthesizeTts(text, voice, rate);
  localState.ttsCache.set(key, res);
  return res;
}

export function renderShadowView(container) {
  const { today, settings } = getState();
  if (!today) {
    container.innerHTML = `<div class="loading-card">正在加载今日跟读素材...</div>`;
    return;
  }

  const lesson = today.lesson;
  const session = today.session;
  const voice = settings?.tts_voice || "ko-KR-SunHiNeural";
  const currentRate = localState.rate || settings?.tts_rate || "1.0x";

  if (localState.lastLessonId !== lesson.id) {
    if (localState.recordingKey) {
      recorder.cancel();
      localState.recordingKey = null;
    }
    sharedPlayer.stop();
    localState.lastLessonId = lesson.id;
  }

  const renderItemCard = (key, item, labelPrefix) => {
    const phon = item.phonetics || {};
    const rules = phon.rules || [];
    const rec = localState.userRecordings.get(key);
    const isRec = localState.recordingKey === key;
    const abStage = localState.abStatus.get(key) || "idle";

    return `
      <div class="chunk-item" data-item-key="${escapeHtml(key)}">
        <div class="chunk-top">
          <div>
            <div class="btn-row" style="margin-bottom:4px;">
              <span class="badge badge-neutral">${escapeHtml(labelPrefix)}</span>
              ${item.grammar_tag ? `<span class="badge">${escapeHtml(item.grammar_tag)}</span>` : ""}
            </div>
            <div class="ko-lg">${escapeHtml(item.ko)}</div>
            ${
              phon.pronounced
                ? `<div class="phonetic-read">实际读音：[${escapeHtml(phon.pronounced)}]</div>`
                : ""
            }
            <div style="margin-top:4px;">${escapeHtml(item.zh)}</div>
            ${item.note_zh ? `<div class="muted" style="margin-top:2px;">要点：${escapeHtml(item.note_zh)}</div>` : ""}
            ${
              rules.length > 0
                ? `<div class="rule-badges">${rules.map((r) => `<span class="badge badge-warn">${escapeHtml(r)}</span>`).join("")}</div>`
                : ""
            }
          </div>

          <div class="btn-row">
            <button type="button" class="btn btn-sm" data-play-a="${escapeHtml(key)}" data-ko="${escapeHtml(item.ko)}">
              ▶ 范读 A (${escapeHtml(currentRate)})
            </button>
            <button type="button" class="btn btn-sm btn-mic ${isRec ? "recording" : ""}" data-rec-b="${escapeHtml(key)}" data-ko="${escapeHtml(item.ko)}">
              ${isRec ? "⏹ 停止录音" : rec ? "🎙 重录 B" : "🎙 跟读录音 B"}
            </button>
            <button type="button" class="btn btn-sm" data-play-b="${escapeHtml(key)}" ${rec ? "" : "disabled"}>
              播放 B
            </button>
            <button type="button" class="btn btn-sm btn-primary" data-play-ab="${escapeHtml(key)}" data-ko="${escapeHtml(item.ko)}" ${rec ? "" : "disabled"}>
              ${abStage === "A" ? "播放 A..." : abStage === "B" ? "播放 B..." : "A/B 对比播放"}
            </button>
          </div>
        </div>
        ${
          rec?.transcript
            ? `<div class="muted" style="margin-top:8px;">ASR 识别：<strong>${escapeHtml(rec.transcript)}</strong></div>`
            : ""
        }
      </div>
    `;
  };

  container.innerHTML = `
    <div class="card">
      <div class="card-header">
        <div>
          <h2 class="card-title">2. 微素材跟读与 A/B 对比 · ${escapeHtml(lesson.title_zh)}</h2>
          <p class="card-subtitle">先看音变规则听懂，再跟读录音并用 A/B 对比校准口型与连音节奏。</p>
        </div>
        <div class="btn-row">
          <button type="button" class="btn btn-sm ${currentRate === "0.85x" ? "btn-primary" : ""}" data-rate-btn="0.85x">0.85x 慢速</button>
          <button type="button" class="btn btn-sm ${currentRate === "1.0x" ? "btn-primary" : ""}" data-rate-btn="1.0x">1.0x 原速</button>
          <button type="button" class="btn btn-sm" id="btn-stop-audio">停止播放</button>
        </div>
      </div>

      <h3 style="margin:0 0 10px;">核心语块 (Chunks)</h3>
      <div class="chunk-list">
        ${(lesson.chunks || [])
          .map((c, idx) => renderItemCard(`${lesson.id}:chunk_${idx}`, c, `语块 ${idx + 1}`))
          .join("")}
      </div>

      <div class="divider"></div>
      <h3 style="margin:0 0 10px;">微对话 (Micro-Dialogue)</h3>
      <div class="dialogue-list">
        ${(lesson.dialogue || [])
          .map((d, idx) => renderItemCard(`${lesson.id}:dial_${idx}`, d, `角色 ${d.speaker || idx + 1}`))
          .join("")}
      </div>

      <div class="divider"></div>
      <div class="btn-row" style="justify-content:space-between;">
        <span class="muted">状态：${session.step_shadow_done ? "步骤 2 已完成" : "完成跟读后即可进入角色实战"}</span>
        <div class="btn-row">
          <button type="button" class="btn btn-success" id="btn-complete-shadow">
            ${session.step_shadow_done ? "进入步骤 3：角色实战" : "完成跟读并进入实战"}
          </button>
        </div>
      </div>
    </div>
  `;

  container.querySelectorAll("[data-rate-btn]").forEach((btn) => {
    btn.addEventListener("click", () => {
      localState.rate = btn.dataset.rateBtn;
      renderShadowView(container);
    });
  });

  container.querySelector("#btn-stop-audio")?.addEventListener("click", () => {
    sharedPlayer.stop();
  });

  container.querySelectorAll("[data-play-a]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const text = btn.dataset.ko;
      btn.disabled = true;
      try {
        const tts = await ensureTtsUrl(text, voice, currentRate);
        await sharedPlayer.playUrl(tts.audio_url);
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        btn.disabled = false;
      }
    });
  });

  container.querySelectorAll("[data-rec-b]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const key = btn.dataset.recB;
      const expectedKo = btn.dataset.ko;

      if (localState.recordingKey === key) {
        localState.recordingKey = null;
        try {
          const rec = await recorder.stop();
          if (rec && rec.blob) {
            const prev = localState.userRecordings.get(key);
            if (prev?.localUrl) URL.revokeObjectURL(prev.localUrl);
            const localUrl = URL.createObjectURL(rec.blob);
            localState.userRecordings.set(key, {
              localUrl,
              serverUrl: null,
              transcript: "",
            });
            renderShadowView(container);

            // Optional non-blocking ASR verification when engine != manual
            if ((settings?.asr_engine || "faster_whisper") === "faster_whisper") {
              api
                .submitAsr({
                  blob: rec.blob,
                  lessonId: lesson.id,
                  initialPrompt: expectedKo,
                  engine: "faster_whisper",
                })
                .then((asrRes) => {
                  const cur = localState.userRecordings.get(key);
                  if (cur) {
                    cur.serverUrl = asrRes.audio_url || null;
                    cur.transcript = asrRes.text || "";
                    if (asrRes.warning) showToast(asrRes.warning, "error", 4500);
                    renderShadowView(container);
                  }
                })
                .catch(() => {});
            }
          }
        } catch (err) {
          showToast(err.message, "error");
          renderShadowView(container);
        }
        return;
      }

      if (localState.recordingKey) {
        recorder.cancel();
        localState.recordingKey = null;
      }
      try {
        await recorder.start();
        localState.recordingKey = key;
        renderShadowView(container);
      } catch (err) {
        localState.recordingKey = null;
        showToast(err.message, "error", 5500);
        renderShadowView(container);
      }
    });
  });

  container.querySelectorAll("[data-play-b]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const key = btn.dataset.playB;
      const rec = localState.userRecordings.get(key);
      if (!rec) return;
      try {
        await sharedPlayer.playUrl(rec.localUrl || rec.serverUrl);
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  });

  container.querySelectorAll("[data-play-ab]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const key = btn.dataset.playAb;
      const text = btn.dataset.ko;
      const rec = localState.userRecordings.get(key);
      if (!rec) {
        showToast("请先点击“跟读录音 B”录制你的声音。", "info");
        return;
      }
      try {
        const tts = await ensureTtsUrl(text, voice, currentRate);
        await sharedPlayer.playAB(tts.audio_url, rec.localUrl || rec.serverUrl, {
          onStage: (stage) => {
            localState.abStatus.set(key, stage);
            renderShadowView(container);
          },
        });
      } catch (err) {
        localState.abStatus.set(key, "idle");
        showToast(err.message, "error");
        renderShadowView(container);
      }
    });
  });

  container.querySelector("#btn-complete-shadow")?.addEventListener("click", async () => {
    try {
      await api.completeShadow(session.id);
      await refreshToday();
      showToast("已完成跟读训练", "success");
      setTab("roleplay");
    } catch (err) {
      showToast(err.message, "error");
    }
  });
}
