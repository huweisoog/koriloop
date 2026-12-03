/**
 * Web Audio 16kHz Mono PCM WAV Recorder, Web Speech (ko-KR) wrapper, and A/B Audio Player.
 * Zero system ffmpeg dependency.
 */

export const TARGET_SAMPLE_RATE = 16000;

/**
 * Downsample Float32 mono PCM buffer to targetRate using linear interpolation.
 */
export function downsampleTo16k(floatSamples, inputRate, targetRate = TARGET_SAMPLE_RATE) {
  if (!floatSamples || floatSamples.length === 0) {
    return new Float32Array(0);
  }
  if (inputRate === targetRate) {
    return floatSamples;
  }
  const ratio = inputRate / targetRate;
  const outputLength = Math.max(1, Math.round(floatSamples.length / ratio));
  const result = new Float32Array(outputLength);

  for (let i = 0; i < outputLength; i += 1) {
    const srcIndex = i * ratio;
    const idx0 = Math.floor(srcIndex);
    const idx1 = Math.min(idx0 + 1, floatSamples.length - 1);
    const frac = srcIndex - idx0;
    result[i] = floatSamples[idx0] * (1 - frac) + floatSamples[idx1] * frac;
  }
  return result;
}

/**
 * Encode Float32 mono samples at 16kHz into a standard 44-byte RIFF/PCM 16-bit WAV Blob.
 */
export function encodeWav16kMono(samples, sampleRate = TARGET_SAMPLE_RATE) {
  const numChannels = 1;
  const bitsPerSample = 16;
  const dataByteLength = samples.length * 2;
  const buffer = new ArrayBuffer(44 + dataByteLength);
  const view = new DataView(buffer);

  const writeAscii = (offset, str) => {
    for (let i = 0; i < str.length; i += 1) {
      view.setUint8(offset + i, str.charCodeAt(i));
    }
  };

  writeAscii(0, "RIFF");
  view.setUint32(4, 36 + dataByteLength, true);
  writeAscii(8, "WAVE");
  writeAscii(12, "fmt ");
  view.setUint32(16, 16, true); // PCM format chunk size
  view.setUint16(20, 1, true); // AudioFormat = 1 (PCM)
  view.setUint16(22, numChannels, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * numChannels * (bitsPerSample / 8), true);
  view.setUint16(32, numChannels * (bitsPerSample / 8), true);
  view.setUint16(34, bitsPerSample, true);
  writeAscii(36, "data");
  view.setUint32(40, dataByteLength, true);

  let offset = 44;
  for (let i = 0; i < samples.length; i += 1) {
    const clamped = Math.max(-1, Math.min(1, samples[i]));
    const int16 = clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff;
    view.setInt16(offset, int16, true);
    offset += 2;
  }

  return new Blob([buffer], { type: "audio/wav" });
}

export function getMicCapabilityError() {
  if (typeof window === "undefined") {
    return "当前环境不支持录音。";
  }
  if (!window.isSecureContext) {
    return "当前页面不是安全上下文（如局域网 HTTP 非 localhost），浏览器禁用麦克风。请改用手动输入/编辑、Web Speech，或在浏览器启用 HTTPS / Insecure origins 权限。";
  }
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    return "当前浏览器不支持 navigator.mediaDevices.getUserMedia 录音，请使用手动输入或支持录音的现代浏览器。";
  }
  return null;
}

export class WavRecorder {
  constructor() {
    this.stream = null;
    this.audioCtx = null;
    this.sourceNode = null;
    this.processorNode = null;
    this.silentGain = null;
    this.chunks = [];
    this.sampleRate = 48000;
    this.isRecording = false;
  }

  async start() {
    if (this.isRecording) return;

    const capErr = getMicCapabilityError();
    if (capErr) {
      const err = new Error(capErr);
      err.isSecureContextError = !window.isSecureContext;
      throw err;
    }

    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) {
      throw new Error("当前浏览器不支持 Web Audio API。");
    }

    try {
      this.stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
        },
      });
    } catch (err) {
      const msg =
        err && err.name === "NotAllowedError"
          ? "麦克风权限被拒绝，请在浏览器地址栏允许麦克风访问或使用手动输入。"
          : `无法开启麦克风：${err?.message || err}`;
      const wrapped = new Error(msg);
      wrapped.cause = err;
      throw wrapped;
    }

    this.chunks = [];
    this.audioCtx = new AudioCtx();
    if (this.audioCtx.state === "suspended") {
      await this.audioCtx.resume();
    }
    this.sampleRate = this.audioCtx.sampleRate || 48000;

    this.sourceNode = this.audioCtx.createMediaStreamSource(this.stream);
    // ScriptProcessorNode provides broad mobile/desktop compatibility without requiring external worklet files
    this.processorNode = this.audioCtx.createScriptProcessor(4096, 1, 1);
    this.silentGain = this.audioCtx.createGain();
    this.silentGain.gain.value = 0;

    this.processorNode.onaudioprocess = (event) => {
      if (!this.isRecording) return;
      const input = event.inputBuffer.getChannelData(0);
      this.chunks.push(new Float32Array(input));
    };

    this.sourceNode.connect(this.processorNode);
    this.processorNode.connect(this.silentGain);
    this.silentGain.connect(this.audioCtx.destination);
    this.isRecording = true;
  }

  async stop() {
    if (!this.isRecording) {
      return null;
    }
    this.isRecording = false;

    const totalLen = this.chunks.reduce((acc, c) => acc + c.length, 0);
    const merged = new Float32Array(totalLen);
    let offset = 0;
    for (const chunk of this.chunks) {
      merged.set(chunk, offset);
      offset += chunk.length;
    }

    this._cleanup();

    const downsampled = downsampleTo16k(merged, this.sampleRate, TARGET_SAMPLE_RATE);
    const blob = encodeWav16kMono(downsampled, TARGET_SAMPLE_RATE);
    const durationSec = downsampled.length / TARGET_SAMPLE_RATE;

    return {
      blob,
      durationSec,
      sampleRate: TARGET_SAMPLE_RATE,
    };
  }

  cancel() {
    this.isRecording = false;
    this.chunks = [];
    this._cleanup();
  }

  _cleanup() {
    try {
      if (this.processorNode) {
        this.processorNode.onaudioprocess = null;
        this.processorNode.disconnect();
      }
      if (this.sourceNode) this.sourceNode.disconnect();
      if (this.silentGain) this.silentGain.disconnect();
      if (this.stream) {
        this.stream.getTracks().forEach((t) => t.stop());
      }
      if (this.audioCtx && this.audioCtx.state !== "closed") {
        this.audioCtx.close().catch(() => {});
      }
    } finally {
      this.processorNode = null;
      this.sourceNode = null;
      this.silentGain = null;
      this.stream = null;
      this.audioCtx = null;
    }
  }
}

export class SpeechRecognizer {
  constructor() {
    this.recognition = null;
    this.isListening = false;
  }

  static isSupported() {
    return Boolean(
      typeof window !== "undefined" &&
        (window.SpeechRecognition || window.webkitSpeechRecognition)
    );
  }

  start({ onInterim = () => {}, onFinal = () => {}, onError = () => {}, onEnd = () => {} } = {}) {
    const Ctor = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Ctor) {
      onError(new Error("当前浏览器不支持 Web Speech API (ko-KR)，请切换 faster-whisper 或手动输入。"));
      return false;
    }

    this.stop();
    const rec = new Ctor();
    rec.lang = "ko-KR";
    rec.interimResults = true;
    rec.continuous = false;
    rec.maxAlternatives = 1;

    let finalTranscript = "";

    rec.onresult = (event) => {
      let interim = "";
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const transcript = event.results[i][0]?.transcript || "";
        if (event.results[i].isFinal) {
          finalTranscript += transcript;
        } else {
          interim += transcript;
        }
      }
      onInterim((finalTranscript + interim).trim());
    };

    rec.onerror = (event) => {
      this.isListening = false;
      onError(new Error(`Web Speech 识别错误: ${event.error || "unknown"}`));
    };

    rec.onend = () => {
      this.isListening = false;
      if (finalTranscript.trim()) {
        onFinal(finalTranscript.trim());
      }
      onEnd(finalTranscript.trim());
    };

    this.recognition = rec;
    this.isListening = true;
    try {
      rec.start();
      return true;
    } catch (err) {
      this.recognition = null;
      this.isListening = false;
      onError(new Error(`无法启动 Web Speech 识别: ${err?.message || err}`));
      return false;
    }
  }

  stop() {
    if (this.recognition) {
      try {
        this.recognition.stop();
      } catch {
        // ignore stop errors when already inactive
      }
      this.recognition = null;
    }
    this.isListening = false;
  }
}

export class ABPlayer {
  constructor() {
    this.currentAudio = null;
    this.abToken = 0;
    this.pauseTimer = null;
    this._pendingSettle = null;
    this._activeStageCb = null;
  }

  _clearAudioAndTimer() {
    if (this.pauseTimer) {
      clearTimeout(this.pauseTimer);
      this.pauseTimer = null;
    }
    if (this.currentAudio) {
      try {
        this.currentAudio.onended = null;
        this.currentAudio.onerror = null;
        this.currentAudio.pause();
        this.currentAudio.currentTime = 0;
      } catch {
        // ignore
      }
      this.currentAudio = null;
    }
    if (this._pendingSettle) {
      const settle = this._pendingSettle;
      this._pendingSettle = null;
      settle(false);
    }
  }

  stop() {
    this.abToken += 1;
    this._clearAudioAndTimer();
    if (this._activeStageCb) {
      const cb = this._activeStageCb;
      this._activeStageCb = null;
      cb("idle");
    }
  }

  _playSingle(url) {
    this._clearAudioAndTimer();

    return new Promise((resolve, reject) => {
      const audio = new Audio(url);
      this.currentAudio = audio;
      let settled = false;

      const finish = (ok, err = null) => {
        if (settled) return;
        settled = true;
        if (this.currentAudio === audio) {
          this.currentAudio = null;
        }
        if (this._pendingSettle === stopResolve) {
          this._pendingSettle = null;
        }
        if (err) reject(err);
        else resolve(ok);
      };

      const stopResolve = () => finish(false);
      this._pendingSettle = stopResolve;

      audio.onended = () => finish(true);
      audio.onerror = () => finish(false, new Error("音频播放失败"));
      audio.play().catch((err) => finish(false, err));
    });
  }

  playUrl(url) {
    if (!url) {
      return Promise.reject(new Error("暂无可播放音频。"));
    }
    this.stop();
    return this._playSingle(url);
  }

  async playAB(standardUrl, userUrl, { gapMs = 450, onStage = () => {} } = {}) {
    if (!standardUrl) {
      throw new Error("请先加载标准范读音频 (A)。");
    }
    if (!userUrl) {
      throw new Error("请先录制你的声音 (B)。");
    }
    this.stop();
    const token = this.abToken;
    this._activeStageCb = onStage;

    try {
      onStage("A");
      const completedA = await this._playSingle(standardUrl);
      if (!completedA || this.abToken !== token) return;

      onStage("gap");
      const completedGap = await new Promise((resolve) => {
        const settleGap = (ok = true) => {
          if (this._pendingSettle === stopGap) {
            this._pendingSettle = null;
          }
          resolve(ok);
        };
        const stopGap = () => settleGap(false);
        this._pendingSettle = stopGap;
        this.pauseTimer = setTimeout(() => {
          this.pauseTimer = null;
          settleGap(true);
        }, gapMs);
      });
      if (!completedGap || this.abToken !== token) return;

      onStage("B");
      await this._playSingle(userUrl);
    } finally {
      if (this.abToken === token && this._activeStageCb === onStage) {
        this._activeStageCb = null;
        onStage("idle");
      }
    }
  }
}

export const sharedPlayer = new ABPlayer();
