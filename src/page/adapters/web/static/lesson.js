// The "Know me" window: teaches P.A.G.E the owner's voice, then the face if the owner wants that.

import { Camera } from "/camera.js";
import { call, send } from "/connection.js";
import { Voice } from "/voice.js";

const $ = (id) => document.getElementById(id);
const SENTENCES = [
  "Page, tell me what is on my calendar for tomorrow morning.",
  "Remind me to water the plants when I get home this evening.",
  "The quick brown fox jumps over the lazy dog by the river.",
  "How long would it take to walk from here to the old bridge?",
  "Please play something quiet, and turn it down a little after nine.",
];
const LOOKS = [
  "Look straight at the camera.",
  "Turn your head a little to the left.",
  "Turn your head a little to the right.",
  "Look a little down, as if at the screen.",
  "Look straight again, with another expression.",
];

function post(path, type, body) {
  const options = { method: "POST", headers: { "Content-Type": type }, body };
  return send(path, options, (response) => response.json());
}

export class Lesson {
  constructor() {
    this.voice = null;
    this.camera = null;
    this.busy = false;
    $("learn-voice").addEventListener("click", () => this.run(() => this.startVoice()));
    $("learn-face").addEventListener("click", () => this.run(() => this.startFace()));
    $("take-photo").addEventListener("click", () => this.run(() => this.takePhoto()));
    $("forget").addEventListener("click", () => this.run(async () => {
      await call("/api/owner/forget", {});
      await this.showKnown();
    }));
    $("lesson-close").addEventListener("click", () => $("lesson").close());
    $("lesson").addEventListener("close", () => this.end());
  }

  async open() {
    $("lesson").showModal();
    await this.run(() => this.showKnown());
  }

  // One step at a time. A problem is shown, and the step can be repeated.
  async run(step) {
    if (this.busy) return;
    this.busy = true;
    $("lesson-problem").textContent = "";
    try {
      await step();
    } catch (error) {
      const refused = error.name === "NotAllowedError" || error.name === "NotFoundError";
      $("lesson-problem").textContent = refused
        ? "The browser gave me no microphone or camera." : error.message;
    } finally {
      this.busy = false;
    }
  }

  async showKnown(news = "") {
    this.end();
    $("lesson-choices").hidden = true;
    const known = await call("/api/owner");
    this.samples = known.samples;
    const now = known.voice
      ? `I answer only to your voice${known.face ? ", and I know your face" : ""}.`
      : "I answer to every voice near the microphone. Teach me yours, and I will answer only to you.";
    $("lesson-text").textContent = `${news} ${now}`.trim();
    $("lesson-line").textContent = "";
    $("lesson-choices").hidden = false;
    $("learn-voice").textContent = known.voice ? "Learn my voice again" : "Learn my voice";
    $("learn-face").textContent = known.face ? "Learn my face again" : "Learn my face too";
    $("learn-face").hidden = !known.voice;
    $("forget").hidden = !known.voice;
  }

  step(text, line, done) {
    $("lesson-choices").hidden = true;
    $("lesson-text").textContent = `${text} ${done + 1} of ${this.samples}.`;
    $("lesson-line").textContent = line;
  }

  async startVoice() {
    this.done = 0;
    const voice = new Voice((sound) => this.run(() => this.heard(sound)), () => {});
    this.voice = voice;
    await voice.start();
    if (this.voice !== voice) return voice.stop(); // The window was closed in the meantime.
    this.askSentence();
  }

  askSentence() {
    this.step("Read this aloud, as you normally speak.", SENTENCES[this.done % SENTENCES.length], this.done);
  }

  async heard({ samples, rate }) {
    const voice = this.voice;
    voice.setDeaf(true);
    try {
      const path = `/api/owner/voice?rate=${rate}&first=${this.done === 0}`;
      const { left } = await post(path, "audio/l16", samples);
      if (this.voice !== voice) return;
      this.done = this.samples - left;
      if (left > 0) return this.askSentence();
      await this.showKnown("I know your voice now.");
    } finally {
      voice.setDeaf(false);
    }
  }

  async startFace() {
    this.done = 0;
    const camera = new Camera($("lesson-video"));
    this.camera = camera;
    await camera.start();
    if (this.camera !== camera) return camera.stop();
    $("lesson-video").hidden = false;
    $("take-photo").hidden = false;
    this.askPhoto();
    $("take-photo").focus();
  }

  askPhoto() {
    this.step("Do this, then press the button. Photo", LOOKS[this.done % LOOKS.length], this.done);
  }

  async takePhoto() {
    const { camera } = this;
    const photo = await camera?.photo();
    if (!photo) throw new Error("The camera gives no picture.");
    const { left } = await post(`/api/owner/face?first=${this.done === 0}`, "image/jpeg", photo);
    if (this.camera !== camera) return;
    this.done = this.samples - left;
    if (left > 0) return this.askPhoto();
    await this.showKnown("I know your face now.");
  }

  end() {
    this.voice?.stop();
    this.camera?.stop();
    this.voice = this.camera = null;
    $("lesson-video").hidden = true;
    $("take-photo").hidden = true;
  }
}
