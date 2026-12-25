// Goal sounds, synthesised live with the Web Audio API. No audio files at all,
// so there is nothing to download and no licensing question.
//
// Browsers only allow audio after a user gesture ("autoplay policy"). The page
// calls `unlock()` on the visitor's first click, tap or key press anywhere;
// until then goal sounds are skipped silently.

export const SOUND_CHOICES = ["ding", "crowd"]; // shown as Ding, Jubel; muting is a separate toggle

/**
 * Sound settings from stored preferences, with the defaults (on, "ding").
 * Understands the old single `sound` setting ("ding", "crowd" or "mute").
 */
export function soundSettings({ on, kind, legacy } = {}) {
  const settings = { on: true, kind: "ding" };
  if (legacy === "mute") settings.on = false;
  else if (SOUND_CHOICES.includes(legacy)) settings.kind = legacy;
  if (typeof on === "boolean") settings.on = on;
  if (SOUND_CHOICES.includes(kind)) settings.kind = kind;
  return settings;
}

const DING_FREQUENCY = 1318; // E6
const DING_VOLUME = 0.35;
const DING_DURATION = 0.9; // seconds
const DING_PARTIALS = [
  { ratio: 1, volume: 1, duration: 1 },
  { ratio: 2.01, volume: 0.35, duration: 0.6 },
  { ratio: 3.02, volume: 0.15, duration: 0.35 },
];

export class GoalSound {
  constructor() {
    this.ctx = null;
    this.noise = null;
  }

  /** True once audio may play in this page. */
  get ready() {
    return this.ctx !== null && this.ctx.state === "running";
  }

  /**
   * Create/resume the AudioContext. Called from user gestures (the first click,
   * tap or key press of a page load, and the speaker button), because browsers
   * need a gesture on every page load. Resolves to whether audio may play.
   */
  async unlock() {
    if (!this.ctx) {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return false;
      this.ctx = new Ctx();
    }
    if (this.ctx.state === "suspended") {
      try {
        await this.ctx.resume();
      } catch {
        return false;
      }
    }
    return this.ready;
  }

  /** Play one of SOUND_CHOICES. Silently does nothing if audio is locked. */
  play(kind) {
    if (kind === "mute" || !this.ready) return;
    if (kind === "crowd") this.crowd();
    else this.ding();
  }

  /**
   * "Ticker-Ding": a bell made of three sine partials.
   * Fundamental 1318 Hz (E6), volume 0.35, 0.9 s; partial 2.01 x f with
   * 0.35 x volume and 0.6 x duration; partial 3.02 x f with 0.15 x volume and
   * 0.35 x duration. Each tone starts at 0.0001, rises exponentially to its
   * level in 10 ms, then decays exponentially to 0.0001 until its end.
   */
  ding() {
    const ctx = this.ctx;
    const start = ctx.currentTime + 0.01;
    for (const partial of DING_PARTIALS) {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.value = DING_FREQUENCY * partial.ratio;
      const level = DING_VOLUME * partial.volume;
      const end = start + DING_DURATION * partial.duration;
      gain.gain.setValueAtTime(0.0001, start);
      gain.gain.exponentialRampToValueAtTime(level, start + 0.01);
      gain.gain.exponentialRampToValueAtTime(0.0001, end);
      osc.connect(gain).connect(ctx.destination);
      osc.start(start);
      osc.stop(end + 0.02);
    }
  }

  /** A short stadium roar: band-filtered noise that swells and fades, plus a crowd "shout". */
  crowd() {
    const ctx = this.ctx;
    const out = this.master(0.9);
    const start = ctx.currentTime + 0.02;
    const length = 2.8;

    // Two noise layers: a warm body and a brighter "voices" band.
    for (const [freq, q, level] of [
      [700, 0.7, 0.9],
      [2300, 1.4, 0.35],
    ]) {
      const src = ctx.createBufferSource();
      src.buffer = this.noiseBuffer();
      src.loop = true;
      const band = ctx.createBiquadFilter();
      band.type = "bandpass";
      band.frequency.value = freq;
      band.Q.value = q;
      const gain = ctx.createGain();
      const g = gain.gain;
      g.setValueAtTime(0.0001, start);
      g.exponentialRampToValueAtTime(level, start + 0.35);
      // Irregular swells so it sounds like many people, not a hiss.
      let t = start + 0.35;
      while (t < start + length - 0.9) {
        t += 0.18 + Math.random() * 0.22;
        g.linearRampToValueAtTime(level * (0.7 + Math.random() * 0.3), t);
      }
      g.exponentialRampToValueAtTime(0.0001, start + length);
      src.connect(band).connect(gain).connect(out);
      src.start(start, Math.random());
      src.stop(start + length + 0.05);
    }

    // A rising "ooo-AAH" formant gives the moment of the goal.
    const voice = ctx.createOscillator();
    voice.type = "sawtooth";
    voice.frequency.setValueAtTime(190, start);
    voice.frequency.linearRampToValueAtTime(260, start + 0.5);
    const formant = ctx.createBiquadFilter();
    formant.type = "bandpass";
    formant.frequency.setValueAtTime(500, start);
    formant.frequency.linearRampToValueAtTime(900, start + 0.5);
    formant.Q.value = 3;
    const vg = ctx.createGain();
    vg.gain.setValueAtTime(0.0001, start);
    vg.gain.exponentialRampToValueAtTime(0.12, start + 0.4);
    vg.gain.exponentialRampToValueAtTime(0.0001, start + 1.6);
    voice.connect(formant).connect(vg).connect(out);
    voice.start(start);
    voice.stop(start + 1.7);
  }

  master(level) {
    const gain = this.ctx.createGain();
    gain.gain.value = level;
    gain.connect(this.ctx.destination);
    return gain;
  }

  noiseBuffer() {
    if (this.noise) return this.noise;
    const seconds = 2;
    const buffer = this.ctx.createBuffer(1, this.ctx.sampleRate * seconds, this.ctx.sampleRate);
    const data = buffer.getChannelData(0);
    for (let i = 0; i < data.length; i += 1) data[i] = Math.random() * 2 - 1;
    this.noise = buffer;
    return buffer;
  }
}
