import { useEffect, useRef } from "react";
import { MascotButton } from "./HarnessMascot";

// Draw once per theme, on a small pixel grid. The same terrain appears at both times of day.
export function Landscape({ night }: { night: boolean }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const context = canvas.current?.getContext("2d");
    if (!context) return;
    const rect = (x: number, y: number, w: number, h: number, color: string) => {
      context.fillStyle = color;
      context.fillRect(Math.floor(x), Math.floor(y), w, h);
    };
    context.clearRect(0, 0, 240, 86);
    let seed = 88;
    function random() {
      seed = (seed * 16807) % 2147483647;
      return seed / 2147483647;
    }
    const far = night ? "#77778a" : "#e8c09c";
    const snow = night ? "#dfcdb5" : "#fff0d9";
    const shade = night ? "#535569" : "#cb8862";
    const middle = night ? "#414354" : "#a45836";
    const pine = night ? "#252c38" : "#51342b";
    const grass = night ? "#80736b" : "#be8554";
    const water = night ? "#3b414e" : "#f2bd87";
    const light = night ? "#ffdb99" : "#f69542";
    const cloud = night ? "#555565" : "#edd1b7";
    if (night) {
      for (let i = 0; i < 48; i++) {
        const x = 10 + Math.floor(random() * 220);
        const y = 2 + Math.floor(random() * 38);
        rect(x, y, 1, 1, i % 3 ? "#b3a0a0" : "#f6c991");
      }
    }
    for (let y = -13; y <= 13; y++) {
      const radius = Math.round(Math.sqrt(170 - y * y));
      const end = night && y < 10 ? 150 - Math.round(Math.sqrt(169 - (y + 4) ** 2)) : 144 + radius;
      rect(144 - radius, 24 + y, Math.max(0, Math.min(144 + radius, end) - (144 - radius)), 1, light);
    }
    for (const [x, y, width] of [[19, 26, 34], [65, 12, 19], [170, 22, 40], [122, 31, 24]]) {
      rect(x, y, width, 2, cloud);
      rect(x + 5, y - 2, Math.floor(width * 0.6), 2, cloud);
      rect(x + 9, y - 4, Math.floor(width * 0.3), 2, cloud);
    }
    if (night) {
      for (const [x, y] of [[49, 12], [122, 10], [161, 29], [183, 7], [211, 34], [107, 19]]) {
        rect(x, y - 1, 1, 3, snow);
        rect(x - 1, y, 3, 1, snow);
      }
    }
    function mountain(center: number, top: number, slope: number) {
      for (let y = top; y < 60; y++) {
        const rise = y - top;
        const left = Math.round(center - rise * slope + random() * 2);
        const right = Math.round(center + rise * 1.25 + random() * 2);
        const crest = center + Math.floor(rise * 0.22 + Math.sin(rise * 0.6) * 1.5);
        rect(left, y, crest - left, 1, rise < 11 + random() * 6 ? snow : far);
        rect(crest, y, right - crest, 1, rise < 9 + random() * 5 ? far : shade);
        if (rise > 10) rect(left + 3, y, 2, 1, snow);
      }
    }
    mountain(163, 30, 1.4);
    mountain(111, 26, 1.2);
    mountain(83, 15, 1.4);
    for (let x = 20; x < 220; x++) {
      const y = Math.floor(43 + Math.sin(x / 16) * 6 + Math.sin(x / 7) * 2 + random() * 3);
      rect(x, y, 1, 61 - y, middle);
    }
    rect(41, 60, 157, 5, water);
    rect(54, 65, 132, 5, water);
    rect(78, 70, 91, 4, water);
    rect(98, 74, 52, 2, water);
    for (let i = 0; i < 50; i++) {
      const y = Math.floor(random() * 15);
      rect(120 + (random() - 0.5) * (138 - y * 7), 60 + y, 2 + Math.floor(random() * 8), 1, i % 3 ? shade : snow);
    }
    for (let i = 0; i < 6; i++) rect(139 - random() * 4, 61 + i * 2, 3 + Math.floor(random() * 8), 1, light);
    function tree(x: number, base: number, height: number, color: string) {
      rect(x, base - height, 1, height, color);
      for (let row = 2; row < height - 2; row++) {
        const width = Math.floor(row * 0.24 + (row % 4) * 0.48);
        rect(x - width, base - height + row, width * 2 + 1, 1, color);
      }
    }
    for (let x = 12; x < 229; x += 3) {
      const distance = Math.abs(x - 128);
      if (distance < 27) continue;
      tree(x, 61, Math.floor(6 + distance * 0.12 + random() * 9), shade);
    }
    for (const [x, y, width] of [[6, 59, 90], [13, 62, 94], [30, 65, 53], [161, 59, 73], [155, 62, 66], [177, 65, 24]]) {
      rect(x, y, width, 3, pine);
      rect(x + 4, y - 1, width - 10, 1, grass);
    }
    for (const x of [16, 24, 34, 48, 88, 175, 189, 200, 215, 224]) {
      tree(x, 60, 14 + Math.floor(random() * 24), pine);
    }
    // A small lookout by the lake.
    rect(54, 48, 25, 12, pine);
    rect(55, 49, 14, 10, night ? "#855333" : "#e77137");
    rect(73, 38, 3, 9, pine);
    for (let y = 0; y < 11; y++) {
      rect(61 - y, 38 + y, 11 + y * 2, 1, pine);
      rect(62 - y, 38 + y, 2, 1, snow);
    }
    rect(58, 51, 4, 5, light);
    rect(65, 51, 3, 9, pine);
    rect(72, 51, 4, 5, light);
    rect(58, 53, 4, 1, pine);
    rect(72, 53, 4, 1, pine);
    for (const x of [4, 22, 78, 153, 204]) rect(x, 69 + x % 5, 8, 1, cloud);
  }, [night]);
  return (
    <div className="mascot-scene">
      <canvas className="landscape" width="240" height="86" ref={canvas} aria-hidden="true" />
      <MascotButton />
    </div>
  );
}
