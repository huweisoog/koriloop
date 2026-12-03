/**
 * KoriLoop REST API Client
 * Matches SPEC.md §9.2 endpoints and request/response schemas.
 */

class ApiError extends Error {
  constructor(message, status, payload = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.payload = payload;
  }
}

async function requestJson(url, options = {}) {
  const res = await fetch(url, options);
  const contentType = res.headers.get("content-type") || "";
  let data = null;

  if (contentType.includes("application/json")) {
    data = await res.json();
  } else {
    const text = await res.text();
    data = text ? { detail: text } : null;
  }

  if (!res.ok) {
    const detail =
      (data && (data.detail || data.message || data.error)) ||
      `请求失败 (HTTP ${res.status})`;
    throw new ApiError(
      typeof detail === "string" ? detail : JSON.stringify(detail),
      res.status,
      data
    );
  }

  return data;
}

function jsonRequest(url, method, body) {
  return requestJson(url, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
}

function buildQuery(params = {}) {
  const qs = new URLSearchParams();
  Object.entries(params).forEach(([key, val]) => {
    if (val !== undefined && val !== null && val !== "") {
      qs.set(key, String(val));
    }
  });
  const str = qs.toString();
  return str ? `?${str}` : "";
}

export const api = {
  getHealth() {
    return requestJson("/api/health");
  },

  getToday(date) {
    return requestJson(`/api/today${buildQuery({ date })}`);
  },

  getLessons(stage) {
    return requestJson(`/api/lessons${buildQuery({ stage })}`);
  },

  getLesson(lessonId) {
    return requestJson(`/api/lessons/${encodeURIComponent(lessonId)}`);
  },

  selectLesson(lessonId, level = null) {
    const payload = { lesson_id: lessonId };
    if (level !== null && level !== undefined) {
      payload.level = Number(level);
    }
    return jsonRequest("/api/lessons/select", "POST", payload);
  },

  generateLesson(stage, topicHint = "") {
    return jsonRequest("/api/lessons/generate", "POST", {
      stage: Number(stage),
      topic_hint: topicHint || "",
    });
  },

  generateDrill(selectForToday = true, stage = null) {
    const payload = { select_for_today: Boolean(selectForToday) };
    if (stage !== null && stage !== undefined) {
      payload.stage = Number(stage);
    }
    return jsonRequest("/api/lessons/drill", "POST", payload);
  },

  analyzePhonetics(text) {
    return jsonRequest("/api/phonetics", "POST", { text });
  },

  synthesizeTts(text, voice = null, rate = null) {
    const payload = { text };
    if (voice) payload.voice = voice;
    if (rate) payload.rate = rate;
    return jsonRequest("/api/tts", "POST", payload);
  },

  async submitAsr({
    blob = null,
    lessonId = "",
    initialPrompt = "",
    transcript = "",
    engine = "faster_whisper",
  }) {
    const form = new FormData();
    if (blob) {
      form.append("audio", blob, "recording.wav");
    }
    if (lessonId) form.append("lesson_id", lessonId);
    if (initialPrompt) form.append("initial_prompt", initialPrompt);
    if (transcript) form.append("transcript", transcript);
    if (engine) form.append("engine", engine);

    return requestJson("/api/asr", {
      method: "POST",
      body: form,
    });
  },

  completeShadow(sessionId) {
    return jsonRequest("/api/shadow/complete", "POST", {
      session_id: Number(sessionId),
    });
  },

  checkRetest({
    errorId,
    userText = "",
    userAudioPath = null,
    mode = "retest",
    rating = null,
    sessionId = null,
  }) {
    const payload = {
      error_id: Number(errorId),
      user_text: userText || "",
      user_audio_path: userAudioPath || null,
      mode,
      rating: rating || null,
      session_id: sessionId !== null && sessionId !== undefined ? Number(sessionId) : null,
    };
    return jsonRequest("/api/retest/check", "POST", payload);
  },

  completeRetest(sessionId) {
    return jsonRequest("/api/retest/complete", "POST", {
      session_id: Number(sessionId),
    });
  },

  startRoleplay({ lessonId = null, level = null, date = null } = {}) {
    const payload = {};
    if (lessonId) payload.lesson_id = lessonId;
    if (level !== null && level !== undefined) payload.level = Number(level);
    if (date) payload.date = date;
    return jsonRequest("/api/roleplay/start", "POST", payload);
  },

  sendRoleplayTurn({
    sessionId,
    userText,
    userAudioPath = null,
    simplerMode = false,
  }) {
    return jsonRequest("/api/roleplay/turn", "POST", {
      session_id: Number(sessionId),
      user_text: userText,
      user_audio_path: userAudioPath || null,
      simpler_mode: Boolean(simplerMode),
    });
  },

  completeRoleplay(sessionId) {
    return jsonRequest("/api/roleplay/complete", "POST", {
      session_id: Number(sessionId),
    });
  },

  getErrors({ status = "", category = "", lessonId = "" } = {}) {
    return requestJson(
      `/api/errors${buildQuery({
        status,
        category,
        lesson_id: lessonId,
      })}`
    );
  },

  getAnalytics(date) {
    return requestJson(`/api/analytics${buildQuery({ date })}`);
  },

  getSettings() {
    return requestJson("/api/settings");
  },

  updateSettings(patch) {
    return jsonRequest("/api/settings", "PUT", patch);
  },

  warmupAsr() {
    return jsonRequest("/api/settings/warmup-asr", "POST");
  },

  getAuthStatus() {
    return requestJson("/api/auth/status");
  },

  login(token) {
    return jsonRequest("/api/auth/login", "POST", { token });
  },

  logout() {
    return jsonRequest("/api/auth/logout", "POST");
  },

  exportBackup() {
    return requestJson("/api/backup/export");
  },

  importBackup(payload) {
    return jsonRequest("/api/backup/import", "POST", payload);
  },
};

export { ApiError };
