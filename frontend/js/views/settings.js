/**
 * View: 设置 (DeepSeek API, Edge-TTS, Faster-Whisper / HF-Mirror Toggle & Warmup)
 */
import { api } from "/js/api.js";
import { getMicCapabilityError } from "/js/audio.js";
import {
  getState,
  refreshSettings,
  refreshToday,
  escapeHtml,
  showToast,
} from "/js/state.js";

const localState = {
  saving: false,
  warming: false,
  warmupMsg: "",
};

export function renderSettingsView(container) {
  const { settings } = getState();
  if (!settings) {
    container.innerHTML = `<div class="loading-card">正在读取系统设置...</div>`;
    return;
  }

  const micCapErr = getMicCapabilityError();

  container.innerHTML = `
    <div class="card">
      <div class="card-header">
        <div>
          <h2 class="card-title">系统设置与语音 / AI 引擎</h2>
          <p class="card-subtitle">所有修改即时保存至本地 SQLite 并立即生效，无需重启服务。</p>
        </div>
        <span class="badge ${settings.has_deepseek_api_key ? "badge-success" : "badge-warn"}">
          ${settings.has_deepseek_api_key ? `API Key 已配置 (${escapeHtml(settings.deepseek_api_key_masked)})` : "未配置 DeepSeek API Key"}
        </span>
      </div>

      ${
        micCapErr
          ? `<div class="alert alert-warn" style="margin-bottom:14px;">
              <strong>局域网/麦克风提示：</strong>${escapeHtml(micCapErr)}
            </div>`
          : ""
      }

      <form id="settings-form">
        <div class="form-grid">
          <div class="field">
            <label for="set-api-key">DeepSeek API Key（留空表示保留当前密钥）</label>
            <input id="set-api-key" class="input" type="password" autocomplete="off" placeholder="${settings.has_deepseek_api_key ? escapeHtml(settings.deepseek_api_key_masked) : "sk-..."}" />
          </div>

          <div class="field">
            <label for="set-base-url">DeepSeek Base URL</label>
            <input id="set-base-url" class="input" type="text" value="${escapeHtml(settings.deepseek_base_url)}" />
          </div>

          <div class="field">
            <label for="set-model">DeepSeek Model</label>
            <input id="set-model" class="input" type="text" value="${escapeHtml(settings.deepseek_model)}" />
          </div>

          <div class="field">
            <label for="set-tts-voice">Edge-TTS 韩语发音人</label>
            <select id="set-tts-voice" class="select">
              <option value="ko-KR-SunHiNeural" ${settings.tts_voice === "ko-KR-SunHiNeural" ? "selected" : ""}>ko-KR-SunHiNeural (女声·自然清晰)</option>
              <option value="ko-KR-InJoonNeural" ${settings.tts_voice === "ko-KR-InJoonNeural" ? "selected" : ""}>ko-KR-InJoonNeural (男声·日常对话)</option>
              <option value="ko-KR-HyunsuMultilingualNeural" ${settings.tts_voice === "ko-KR-HyunsuMultilingualNeural" ? "selected" : ""}>ko-KR-HyunsuMultilingualNeural (男声·多语种)</option>
            </select>
          </div>

          <div class="field">
            <label for="set-tts-rate">默认语速</label>
            <select id="set-tts-rate" class="select">
              <option value="0.8x" ${settings.tts_rate === "0.8x" ? "selected" : ""}>0.8x</option>
              <option value="0.85x" ${settings.tts_rate === "0.85x" ? "selected" : ""}>0.85x (推荐跟读)</option>
              <option value="0.9x" ${settings.tts_rate === "0.9x" ? "selected" : ""}>0.9x</option>
              <option value="1.0x" ${settings.tts_rate === "1.0x" ? "selected" : ""}>1.0x (正常)</option>
              <option value="1.1x" ${settings.tts_rate === "1.1x" ? "selected" : ""}>1.1x (进阶)</option>
            </select>
          </div>

          <div class="field">
            <label for="set-asr-engine">语音识别 (ASR) 模式</label>
            <select id="set-asr-engine" class="select">
              <option value="faster_whisper" ${settings.asr_engine === "faster_whisper" ? "selected" : ""}>faster-whisper 本地 CPU 识别</option>
              <option value="web_speech" ${settings.asr_engine === "web_speech" ? "selected" : ""}>浏览器 Web Speech API (ko-KR)</option>
              <option value="manual" ${settings.asr_engine === "manual" ? "selected" : ""}>手动文本输入 / 兜底模式</option>
            </select>
          </div>

          <div class="field">
            <label for="set-whisper-model">Whisper 模型规格</label>
            <select id="set-whisper-model" class="select">
              <option value="tiny" ${settings.whisper_model === "tiny" ? "selected" : ""}>tiny (最快)</option>
              <option value="base" ${settings.whisper_model === "base" ? "selected" : ""}>base (轻量)</option>
              <option value="small" ${settings.whisper_model === "small" ? "selected" : ""}>small (推荐·精度平衡)</option>
              <option value="medium" ${settings.whisper_model === "medium" ? "selected" : ""}>medium (高精度·较慢)</option>
            </select>
          </div>

          <div class="field">
            <label for="set-daily-goal">每日目标时长（分钟）</label>
            <input id="set-daily-goal" class="input" type="number" min="15" max="240" value="${escapeHtml(settings.daily_goal_minutes)}" />
          </div>
        </div>

        <div class="divider"></div>

        <div class="chunk-item" style="margin-bottom:14px;">
          <div class="btn-row" style="justify-content:space-between;">
            <div>
              <label style="display:flex; align-items:center; gap:8px; cursor:pointer; font-weight:600;">
                <input type="checkbox" id="set-use-hf-mirror" ${settings.use_hf_mirror ? "checked" : ""} />
                启用 HuggingFace 国内镜像 (hf-mirror.com)
              </label>
              <div class="muted" style="margin-top:4px;">
                默认关闭；若下载 <code>faster-whisper</code> 模型超时，可开启此项并点击右侧“预热/下载 ASR 模型”。
                当前 Endpoint：<code>${escapeHtml(settings.hf_endpoint || "官方默认 (https://huggingface.co)")}</code>
              </div>
            </div>
            <div class="btn-row">
              <span class="badge ${settings.asr_model_loaded ? "badge-success" : "badge-neutral"}">
                ${settings.asr_model_loaded ? "ASR 模型已就绪" : "ASR 模型未预热"}
              </span>
              <button type="button" class="btn btn-sm" id="btn-warmup-asr" ${localState.warming ? "disabled" : ""}>
                ${localState.warming ? "预热/下载中..." : "预热/下载 ASR 模型"}
              </button>
            </div>
          </div>
          ${
            localState.warmupMsg
              ? `<div class="muted" style="margin-top:8px;">${escapeHtml(localState.warmupMsg)}</div>`
              : ""
          }
        </div>

        <div class="btn-row">
          <button type="submit" class="btn btn-primary" id="btn-save-settings" ${localState.saving ? "disabled" : ""}>
            ${localState.saving ? "保存中..." : "保存设置"}
          </button>
        </div>
      </form>
    </div>

    <div class="card">
      <div class="card-header">
        <div>
          <h2 class="card-title">学习进度备份与云端同步</h2>
          <p class="card-subtitle">导出/导入 JSON（含错题本、复习调度、自定义课程与对话记录，不含 API Key），方便电脑与手机云端同步或防容器重启丢失。</p>
        </div>
      </div>
      <div class="btn-row">
        <button type="button" class="btn" id="btn-export-backup">导出学习进度 (.json)</button>
        <label class="btn" for="input-import-backup" style="cursor:pointer;">导入学习进度 (.json)</label>
        <input id="input-import-backup" type="file" accept="application/json,.json" hidden />
        <button type="button" class="btn btn-danger" id="btn-logout-auth" hidden>锁定 / 退出登录</button>
      </div>
    </div>
  `;

  container.querySelector("#settings-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    localState.saving = true;
    const patch = {
      deepseek_base_url: container.querySelector("#set-base-url").value.trim(),
      deepseek_model: container.querySelector("#set-model").value.trim(),
      tts_voice: container.querySelector("#set-tts-voice").value,
      tts_rate: container.querySelector("#set-tts-rate").value,
      asr_engine: container.querySelector("#set-asr-engine").value,
      whisper_model: container.querySelector("#set-whisper-model").value,
      use_hf_mirror: container.querySelector("#set-use-hf-mirror").checked,
      daily_goal_minutes: Number(container.querySelector("#set-daily-goal").value) || 60,
    };
    const keyVal = container.querySelector("#set-api-key").value.trim();
    if (keyVal) {
      patch.deepseek_api_key = keyVal;
    }

    try {
      await api.updateSettings(patch);
      await Promise.all([refreshSettings(), refreshToday()]);
      showToast("设置已保存并立即生效", "success");
    } catch (err) {
      showToast(err.message, "error", 5000);
    } finally {
      localState.saving = false;
      renderSettingsView(container);
    }
  });

  container.querySelector("#btn-warmup-asr")?.addEventListener("click", async () => {
    localState.warming = true;
    localState.warmupMsg = "正在加载/下载 Whisper 模型，首次可能需要 1~3 分钟...";
    renderSettingsView(container);
    try {
      const useMirror = container.querySelector("#set-use-hf-mirror")?.checked;
      await api.updateSettings({
        use_hf_mirror: Boolean(useMirror),
        whisper_model: container.querySelector("#set-whisper-model")?.value || settings.whisper_model,
      });
      const res = await api.warmupAsr();
      localState.warmupMsg = `${res.ok ? "成功" : "失败"}：${res.detail || ""}（Endpoint: ${res.hf_endpoint || "官方"}）`;
      await refreshSettings();
      showToast(res.ok ? "ASR 模型预热成功" : `预热失败：${res.detail}`, res.ok ? "success" : "error", 5000);
    } catch (err) {
      localState.warmupMsg = err.message;
      showToast(err.message, "error", 5000);
    } finally {
      localState.warming = false;
      renderSettingsView(container);
    }
  });

  container.querySelector("#btn-export-backup")?.addEventListener("click", async () => {
    try {
      const snapshot = await api.exportBackup();
      const blob = new Blob([JSON.stringify(snapshot, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `koriloop-backup-${new Date().toISOString().slice(0, 10)}.json`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      showToast("学习进度备份已导出（不含 API Key）", "success");
    } catch (err) {
      showToast(`导出失败：${err.message}`, "error", 5000);
    }
  });

  container.querySelector("#input-import-backup")?.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const text = await file.text();
      const parsed = JSON.parse(text);
      const res = await api.importBackup(parsed);
      await Promise.all([refreshSettings(), refreshToday()]);
      const c = res.imported || {};
      showToast(
        `导入成功：${c.daily_sessions ?? 0} 天记录、${c.error_items ?? 0} 条错题`,
        "success",
        5000
      );
      renderSettingsView(container);
    } catch (err) {
      showToast(`导入失败：${err.message}`, "error", 5000);
    } finally {
      e.target.value = "";
    }
  });

  const logoutBtn = container.querySelector("#btn-logout-auth");
  if (logoutBtn) {
    api
      .getAuthStatus()
      .then((st) => {
        if (st?.auth_required) {
          logoutBtn.hidden = false;
        }
      })
      .catch(() => {});

    logoutBtn.addEventListener("click", async () => {
      try {
        await api.logout();
        window.location.reload();
      } catch (err) {
        showToast(err.message, "error", 4000);
      }
    });
  }
}
