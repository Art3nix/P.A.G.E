// Listens for sentences, and plays answers. What words they are is worked out on the server.

const LONGEST_SECONDS = 20;
const SHORTEST_SECONDS = 0.35;
const SHORTEST_STOP_SECONDS = 0.15; // While P.A.G.E speaks, a quick "stop" counts.
const BEFORE_SECONDS = 0.35; // Kept from before the voice was noticed, so that no word is cut off.
const PAUSE_SECONDS = 0.8; // This much silence ends a sentence.
const QUIETEST_VOICE = 0.008;
const TIMES_LOUDER = 3; // How much louder than the room a voice is.
const FEW_WORDS_SECONDS = 0.8; // Nobody says a few words in less, so there is no need to look earlier.
const LOOK_AGAIN_SECONDS = 0.4;
const LATEST_SECONDS = 4; // How much of the last sound is searched for words.

// Finds sentences in a stream of sound. `onSentence` gets a list of pieces for each.
export class SentenceFinder {
  constructor(rate, onSentence) {
    this.rate = rate;
    this.onSentence = onSentence;
    this.shortest = SHORTEST_SECONDS;
    this.room = 0.002; // How loud the room is without a voice.
    this.reset();
  }

  reset() {
    this.before = [];
    this.sentence = null;
    this.quiet = 0;
    this.voiced = 0;
  }

  // The end of the sentence that is still being spoken.
  latest(seconds) {
    const all = this.sentence ?? [];
    return all.slice(-Math.ceil((seconds * this.rate) / (all[0]?.length || 1)));
  }

  add(piece) {
    const seconds = piece.length / this.rate;
    let sum = 0;
    for (const sample of piece) sum += sample * sample;
    const loudness = Math.sqrt(sum / piece.length);
    const isVoice = loudness > Math.max(QUIETEST_VOICE, this.room * TIMES_LOUDER);
    if (this.sentence === null) {
      if (!isVoice) {
        this.room += (loudness - this.room) * Math.min(1, seconds);
        this.before.push(piece);
        while (this.before.length * seconds > BEFORE_SECONDS) this.before.shift();
        return;
      }
      this.sentence = this.before;
      this.before = [];
      this.quiet = 0;
      this.voiced = 0;
    }
    this.sentence.push(piece);
    this.quiet = isVoice ? 0 : this.quiet + seconds;
    if (isVoice) this.voiced += seconds;
    const tooLong = this.sentence.length * seconds > LONGEST_SECONDS;
    if (this.quiet < PAUSE_SECONDS && !tooLong) return;
    const { sentence, voiced } = this;
    this.reset();
    // Noise that never ends is the room, not a voice.
    if (tooLong) this.room = Math.max(this.room, loudness);
    if (voiced >= this.shortest) this.onSentence(sentence);
  }
}

// Turns pieces into signed 16-bit samples, at a lower rate if that is enough for speech.
export function toRecording(pieces, rate) {
  const step = Math.max(1, Math.floor(rate / 16000));
  const all = new Float32Array(pieces.reduce((sum, piece) => sum + piece.length, 0));
  let place = 0;
  for (const piece of pieces) {
    all.set(piece, place);
    place += piece.length;
  }
  const samples = new DataView(new ArrayBuffer(Math.floor(all.length / step) * 2));
  for (let index = 0; index * 2 < samples.byteLength; index++) {
    let sum = 0;
    for (let near = 0; near < step; near++) sum += all[index * step + near];
    const value = Math.max(-1, Math.min(1, sum / step));
    samples.setInt16(index * 2, Math.round(value * 32767), true);
  }
  return { samples: samples.buffer, rate: Math.round(rate / step) };
}

// Cuts a stream of WAV files, one after the other, into the single files. Each tells its own length.
export async function* soundFiles(reader) {
  let bytes = new Uint8Array(0);
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    const more = new Uint8Array(bytes.length + value.length);
    more.set(bytes);
    more.set(value, bytes.length);
    bytes = more;
    while (bytes.length >= 8) {
      const size = 8 + new DataView(bytes.buffer, bytes.byteOffset).getUint32(4, true);
      if (bytes.length < size) break;
      yield bytes.slice(0, size).buffer;
      bytes = bytes.subarray(size);
    }
  }
}

export class Voice {
  // `onSentence` gets a recording. `onLevel` gets how loud P.A.G.E speaks, from 0 to 1. `interrupts`
  // gets what was said last while P.A.G.E speaks, and answers whether that is reason to fall silent.
  constructor(onSentence, onLevel, interrupts = async () => false) {
    this.onSentence = onSentence;
    this.onLevel = onLevel;
    this.interrupts = interrupts;
    this.deaf = false; // While P.A.G.E thinks.
    this.finish = null; // Ends what is playing.
    this.spokeUntil = 0;
    this.paused = false; // Somebody is talking over P.A.G.E, and may turn out to mean it.
    this.looking = false;
    this.lookAt = FEW_WORDS_SECONDS;
  }

  async start() {
    if (!navigator.mediaDevices) {
      throw new Error("The browser allows the microphone only on this machine or over https.");
    }
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 },
    });
    this.sound = new AudioContext();
    this.speaker = new AudioContext(); // Apart from the microphone, so that it can pause alone.
    await this.sound.audioWorklet.addModule("/microphone.js");
    await this.sound.resume();
    await this.speaker.resume();
    const rate = this.sound.sampleRate;
    this.finder = new SentenceFinder(rate, (pieces) => this.onSentence(toRecording(pieces, rate)));
    const microphone = new AudioWorkletNode(this.sound, "microphone", { numberOfOutputs: 0 });
    microphone.port.onmessage = ({ data }) => {
      if (this.deaf) return;
      this.finder.shortest = this.playing ? SHORTEST_STOP_SECONDS : SHORTEST_SECONDS;
      this.finder.add(data);
      this.look().catch(() => {}); // Then P.A.G.E just goes on.
    };
    this.sound.createMediaStreamSource(this.stream).connect(microphone);
  }

  setDeaf(deaf) {
    if (deaf && !this.deaf) {
      this.finder?.reset();
      this.resume(); // The end of what was said will not come any more.
    }
    this.deaf = deaf;
  }

  // Pauses the speech once somebody has said a few words over it. `onSentence` gets the whole
  // sentence later, and must then call `hush` or `resume`.
  async look() {
    const { finder } = this;
    if (finder.voiced < FEW_WORDS_SECONDS) this.lookAt = FEW_WORDS_SECONDS;
    if (!this.finish || this.paused || this.looking || finder.voiced < this.lookAt) return;
    this.lookAt = finder.voiced + LOOK_AGAIN_SECONDS;
    this.looking = true;
    const { finish } = this;
    const { sentence } = finder;
    try {
      const said = await this.interrupts(toRecording(finder.latest(LATEST_SECONDS), finder.rate));
      // Only if the sentence and the speech both still go on.
      if (said && finder.sentence === sentence && this.finish === finish) this.pause();
    } finally {
      this.looking = false;
    }
  }

  get playing() {
    return this.finish !== null;
  }

  pause() {
    this.paused = true;
    this.speaker.suspend();
  }

  // Goes on where `pause` stopped it, so that nothing is left out.
  resume() {
    if (!this.paused) return;
    this.paused = false;
    this.speaker?.resume();
  }

  // Plays the sound files of an answer while they arrive, one right after the other. Ends when the
  // last is over or `hush` was called.
  async play(response) {
    this.hush(); // Never two answers at once.
    const sound = this.speaker;
    const reader = response.body.getReader();
    const sources = [];
    let hushed = false;
    let finish;
    const silence = new Promise((resolve) => {
      finish = this.finish = () => {
        hushed = true;
        reader.cancel().catch(() => {}); // The server then makes no more of it.
        sources.forEach((source) => source.stop());
        resolve(); // The browser does not tell the end of a sound that `stop` cut off.
      };
    });
    const meter = sound.createAnalyser();
    meter.fftSize = 512;
    meter.connect(sound.destination);
    const samples = new Float32Array(meter.fftSize);
    const timer = setInterval(() => {
      meter.getFloatTimeDomainData(samples);
      const power = samples.reduce((sum, sample) => sum + sample * sample, 0) / samples.length;
      this.onLevel(this.paused ? 0 : Math.min(1, Math.sqrt(power) * 5));
    }, 50);
    const playAll = async () => {
      let end = 0; // When everything so far is over, on the clock of `sound`.
      let over;
      for await (const file of soundFiles(reader)) {
        if (hushed) return;
        const buffer = await sound.decodeAudioData(file);
        if (hushed) return;
        const source = sound.createBufferSource();
        source.buffer = buffer;
        source.connect(meter);
        over = new Promise((resolve) => { source.onended = resolve; });
        const start = Math.max(end, sound.currentTime);
        source.start(start);
        end = start + buffer.duration;
        sources.push(source);
      }
      await over;
    };
    try {
      await Promise.race([playAll(), silence]);
    } finally {
      clearInterval(timer);
      meter.disconnect();
      if (this.finish === finish) this.finish = null;
      this.spokeUntil = performance.now();
      this.onLevel(0);
    }
  }

  hush() {
    this.finish?.();
    this.finish = null;
    this.resume();
  }

  stop() {
    this.hush();
    this.stream?.getTracks().forEach((track) => track.stop());
    this.sound?.close();
    this.speaker?.close();
    this.stream = this.sound = this.speaker = this.finder = undefined;
  }
}
