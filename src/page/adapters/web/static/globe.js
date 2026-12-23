// The globe in its rings. It turns by itself, and shows what P.A.G.E is doing.

import { LAND } from "/land.js";

const ICE = "127, 227, 224";
const HOT = "255, 106, 74";
const TILT = 0.35;
const DEGREE = Math.PI / 180;
const FULL = Math.PI * 2;
const TICKS = 120;

function landPoints() {
  const points = [];
  LAND.forEach((row, index) => {
    const latitude = (-60 + index * 2.5) * DEGREE;
    const count = Math.round((360 * Math.cos(latitude)) / 2.5);
    let place = 0;
    for (const [, kind, length] of row.matchAll(/([.L])(\d+)/g)) {
      const end = place + Number(length);
      if (kind === "L") {
        for (let at = place; at < end; at++) {
          points.push([latitude, (-180 + (360 * (at + 0.5)) / count) * DEGREE]);
        }
      }
      place = end;
    }
  });
  return points;
}

export class Globe {
  constructor(canvas) {
    this.canvas = canvas;
    this.brush = canvas.getContext("2d");
    this.land = landPoints();
    this.spots = []; // Latitude and longitude of what to mark.
    this.mood = "idle"; // Or "thinking".
    this.loudness = 0; // How loud P.A.G.E speaks, from 0 to 1.
    this.day = 0; // How much of the day has passed.
    this.turned = -0.2;
    this.level = 0;
    this.still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    this.held = null;
    canvas.addEventListener("pointerdown", (event) => { this.held = event.clientX; });
    addEventListener("pointerup", () => { this.held = null; });
    addEventListener("pointermove", (event) => {
      if (this.held === null) return;
      this.turned += (event.clientX - this.held) / 180;
      this.held = event.clientX;
      if (this.still) this.draw(0);
    });
    new ResizeObserver(() => this.fit()).observe(canvas);
    if (!this.still) requestAnimationFrame((time) => this.run(time));
  }

  // Marks places, and turns the first one to the front when it is new.
  mark(spots) {
    if (JSON.stringify(spots) === JSON.stringify(this.spots)) return;
    this.spots = spots;
    if (spots.length) this.turned = -spots[0][1] * DEGREE;
    this.draw(0);
  }

  fit() {
    const { width, height } = this.canvas.getBoundingClientRect();
    const sharpness = Math.min(devicePixelRatio || 1, 2);
    this.width = width;
    this.height = height;
    this.canvas.width = width * sharpness;
    this.canvas.height = height * sharpness;
    this.brush.setTransform(sharpness, 0, 0, sharpness, 0, 0);
    this.draw(performance.now());
  }

  run(time) {
    if (this.held === null) this.turned += 0.0012;
    this.draw(time);
    requestAnimationFrame((next) => this.run(next));
  }

  // Where a place is seen: right, up and towards the viewer, each from -1 to 1.
  seen(latitude, longitude) {
    const angle = longitude + this.turned;
    const across = Math.cos(latitude) * Math.cos(angle);
    const up = Math.sin(latitude);
    return [
      Math.cos(latitude) * Math.sin(angle),
      up * Math.cos(TILT) - across * Math.sin(TILT),
      up * Math.sin(TILT) + across * Math.cos(TILT),
    ];
  }

  ring(radius, from, to, width, color) {
    this.brush.beginPath();
    this.brush.arc(this.width / 2, this.height / 2, radius, from, to);
    this.brush.lineWidth = width;
    this.brush.strokeStyle = color;
    this.brush.stroke();
  }

  spoke(angle, from, to, width, color) {
    const [x, y] = [Math.cos(angle), Math.sin(angle)];
    this.brush.beginPath();
    this.brush.moveTo(this.width / 2 + x * from, this.height / 2 + y * from);
    this.brush.lineTo(this.width / 2 + x * to, this.height / 2 + y * to);
    this.brush.lineWidth = width;
    this.brush.strokeStyle = color;
    this.brush.stroke();
  }

  draw(time) {
    if (!this.width || !this.height) return;
    this.brush.clearRect(0, 0, this.width, this.height);
    const size = Math.max(10, Math.min(this.width, this.height) / 2 - 6);
    const seconds = time / 1000;
    this.level += (this.loudness - this.level) * 0.25;
    this.drawBall(size * 0.6, seconds);
    this.drawRings(size, seconds);
  }

  drawBall(radius, seconds) {
    const [brush, x0, y0] = [this.brush, this.width / 2, this.height / 2];
    const shade = brush.createRadialGradient(
      x0 - radius * 0.3, y0 - radius * 0.4, radius * 0.1, x0, y0, radius);
    shade.addColorStop(0, "#12484c");
    shade.addColorStop(1, "#062024");
    brush.fillStyle = shade;
    brush.beginPath();
    brush.arc(x0, y0, radius, 0, FULL);
    brush.fill();
    for (const [latitude, longitude] of this.land) {
      const [x, y, near] = this.seen(latitude, longitude);
      if (near < 0.02) continue;
      const lit = x * -0.55 + y * 0.5 + near * 0.55 > 0.25;
      brush.fillStyle = lit
        ? `rgba(190, 246, 242, ${0.35 + 0.6 * near})`
        : `rgba(90, 165, 165, ${0.25 + 0.45 * near})`;
      const dot = Math.max(1, radius / 115) * (0.7 + 0.5 * near);
      brush.fillRect(x0 + x * radius - dot / 2, y0 - y * radius - dot / 2, dot, dot);
    }
    for (const [latitude, longitude] of this.spots) {
      const [x, y, near] = this.seen(latitude * DEGREE, longitude * DEGREE);
      if (near < 0.1) continue;
      brush.fillStyle = `rgb(${HOT})`;
      brush.beginPath();
      brush.arc(x0 + x * radius, y0 - y * radius, 3.5, 0, FULL);
      brush.fill();
      const wave = (seconds * 0.6) % 1;
      brush.strokeStyle = `rgba(${HOT}, ${1 - wave})`;
      brush.lineWidth = 1.2;
      brush.beginPath();
      brush.arc(x0 + x * radius, y0 - y * radius, 4 + wave * 16, 0, FULL);
      brush.stroke();
    }
    this.ring(radius + 3, 0, FULL, 1.5, `rgba(${ICE}, .7)`);
  }

  drawRings(size, seconds) {
    const top = -Math.PI / 2;
    // The voice.
    for (let index = 0; index < TICKS; index++) {
      const wobble = Math.sin(index * 0.9 + seconds * 6) * Math.sin(index * 0.37 - seconds * 3);
      const length = 3 + this.level * size * 0.1 * Math.abs(wobble);
      const angle = top + (index / TICKS) * FULL;
      const color = `rgba(${ICE}, ${0.35 + this.level * 0.6})`;
      this.spoke(angle, size * 0.72, size * 0.72 + length, 2, color);
    }
    // Fast while it thinks.
    const turn = seconds * (this.mood === "thinking" ? 2.4 : 0.25);
    this.ring(size * 0.88, turn, turn + 1.7, 5, `rgba(${ICE}, .75)`);
    this.ring(size * 0.88, turn + 2.2, turn + 3, 5, `rgba(${ICE}, .3)`);
    this.ring(size * 0.88, turn + 3.6, turn + 5.6, 1.5, `rgba(${ICE}, .5)`);
    // The day: what has passed, on a clock face of 24 hours.
    const now = top + FULL * this.day;
    this.ring(size * 0.95, top, now, 2.5, `rgb(${HOT})`);
    this.ring(size * 0.95, now, top + FULL, 2.5, `rgba(${ICE}, .15)`);
    for (let hour = 0; hour < 24; hour++) {
      const width = hour % 6 ? 1 : 2.5;
      this.spoke((hour / 24) * FULL, size * 0.98, size * 1.012, width, `rgba(${ICE}, .45)`);
    }
  }
}
