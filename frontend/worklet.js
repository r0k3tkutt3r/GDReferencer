// AudioWorkletProcessor: downsample mic input to 16kHz mono Float32, post chunks to main thread.
const TARGET_RATE = 16000;
const CHUNK_SAMPLES = 4000; // ~250ms at 16kHz

class DownsamplerProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this._inputRate = sampleRate; // global from AudioWorkletGlobalScope
    this._ratio = this._inputRate / TARGET_RATE;
    this._acc = [];
    this._readIndex = 0;
    this._chunkCount = 0;
    this._tickCount = 0;
    this._reportedNoInput = false;
    this.port.postMessage({ type: "init", inputRate: this._inputRate });
  }

  process(inputs, outputs) {
    try {
      this._tickCount++;
      const input = inputs[0];
      const hasInput = input && input.length > 0 && input[0] && input[0].length > 0;

      // Periodically report aliveness so the main thread can tell the worklet is processing.
      if (this._tickCount % 50 === 0) {
        this.port.postMessage({
          type: "stats",
          ticks: this._tickCount,
          chunks: this._chunkCount,
          hasInput,
        });
      }

      // Always write silence to outputs so any downstream graph stays clean.
      const out0 = outputs[0];
      if (out0) {
        for (let c = 0; c < out0.length; c++) {
          out0[c].fill(0);
        }
      }

      if (!hasInput) {
        if (!this._reportedNoInput && this._tickCount > 30) {
          this._reportedNoInput = true;
          this.port.postMessage({ type: "warn", message: "no input audio after 30 ticks" });
        }
        return true;
      }

      const channel = input[0];

      // Append new samples to running buffer
      for (let i = 0; i < channel.length; i++) {
        this._acc.push(channel[i]);
      }

      // Resample by simple linear interpolation
      const resampled = [];
      while (this._readIndex + 1 < this._acc.length) {
        const idx = this._readIndex;
        const i0 = Math.floor(idx);
        const i1 = i0 + 1;
        if (i1 >= this._acc.length) break;
        const frac = idx - i0;
        resampled.push(this._acc[i0] * (1 - frac) + this._acc[i1] * frac);
        this._readIndex += this._ratio;
      }

      // Drop consumed samples
      const consumed = Math.floor(this._readIndex);
      if (consumed > 0) {
        this._acc.splice(0, consumed);
        this._readIndex -= consumed;
      }

      // Emit fixed-size chunks to main thread
      if (resampled.length > 0) {
        this._pending = (this._pending || []).concat(resampled);
        while (this._pending.length >= CHUNK_SAMPLES) {
          const chunk = new Float32Array(this._pending.slice(0, CHUNK_SAMPLES));
          this._pending = this._pending.slice(CHUNK_SAMPLES);
          this._chunkCount++;
          this.port.postMessage({ type: "audio", samples: chunk }, [chunk.buffer]);
        }
      }
    } catch (err) {
      this.port.postMessage({ type: "error", message: String(err && err.message || err) });
    }
    return true;
  }
}

registerProcessor("downsampler", DownsamplerProcessor);
