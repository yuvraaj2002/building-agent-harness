import { useEffect, useRef } from "react";
import { MascotButton } from "./HarnessMascot";

// Draw on a low-resolution grid so the scene stays crisp at different window sizes.
export function Landscape({ night }: { night: boolean }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const context = canvas.current?.getContext("2d");
    if (!context) return;
    const rect = (x: number, y: number, w: number, h: number, color: string) => {
      if (w <= 0 || h <= 0) return;
      context.fillStyle = color;
      context.fillRect(Math.floor(x), Math.floor(y), Math.ceil(w), Math.ceil(h));
    };
    context.clearRect(0, 0, 360, 110);
    let seed = 88;
    const random = () => {
      seed = (seed * 16807) % 2147483647;
      return seed / 2147483647;
    };
    const palette = night ? {
      far: "#74768b", snow: "#b4abb1", ridge: "#51566e", hill: "#42495e",
      forest: "#303b48", needles: "#3c4955", bank: "#62554f", grass: "#887466",
      water: "#394858", ripple: "#74808a", glow: "#d6a77d", cloud: "#68677b",
      cabin: "#805f4d", roof: "#454454", window: "#edbb7b",
    } : {
      far: "#d9b79e", snow: "#f3deca", ridge: "#ba866b", hill: "#a5755c",
      forest: "#76564a", needles: "#92715b", bank: "#a77a59", grass: "#c59b74",
      water: "#e5c1a1", ripple: "#c69477", glow: "#d89559", cloud: "#ddc3ad",
      cabin: "#b47a57", roof: "#755748", window: "#f3c383",
    };

    if (night) {
      for (let i = 0; i < 85; i++) {
        const x = 8 + random() * 344;
        const y = 3 + random() * 43;
        rect(x, y, 1, 1, i % 4 ? palette.cloud : palette.glow);
        if (i % 19 === 0) {
          rect(x - 1, y, 3, 1, palette.snow);
          rect(x, y - 1, 1, 3, palette.snow);
        }
      }
    }

    // Sun or moon behind the ridgelines.
    for (let y = -15; y <= 15; y++) {
      const radius = Math.round(Math.sqrt(225 - y * y));
      const cut = night ? Math.max(0, 10 - Math.abs(y + 4)) : 0;
      rect(222 - radius, 24 + y, Math.max(0, radius * 2 - cut), 1, palette.glow);
    }
    for (const [x, y, width] of [[12, 33, 35], [73, 15, 27], [157, 29, 32], [258, 18, 39], [309, 38, 34]]) {
      rect(x, y, width, 2, palette.cloud);
      rect(x + 5, y - 2, width * .65, 2, palette.cloud);
      rect(x + 11, y - 4, width * .3, 2, palette.cloud);
    }
    function mountain(center: number, top: number, slope: number) {
      for (let y = top; y < 78; y++) {
        const rise = y - top;
        const left = Math.round(center - rise * slope + random() * 2);
        const right = Math.round(center + rise * slope * 1.15 + random() * 2);
        const crest = center + Math.floor(rise * .18 + Math.sin(rise * .45) * 1.5);
        rect(left, y, crest - left, 1, rise < 13 + random() * 6 ? palette.snow : palette.far);
        rect(crest, y, right - crest, 1, rise < 9 + random() * 5 ? palette.far : palette.ridge);
        if (rise > 14 && y % 3 === 0) rect(left + 3, y, 3, 1, palette.far);
      }
    }
    mountain(29, 34, 1.1);
    mountain(311, 31, 1.3);
    mountain(254, 25, 1.3);
    mountain(142, 30, 1.2);
    mountain(100, 14, 1.35);

    // Rolling foothills and distant forest.
    for (let x = 0; x < 360; x++) {
      const y = Math.floor(57 + Math.sin(x / 24) * 6 + Math.sin(x / 9) * 2 + random() * 2);
      rect(x, y, 1, 23 + 77 - y, palette.hill);
    }
    function tree(x: number, base: number, height: number, color: string) {
      rect(x, base - height, 1, height, color);
      for (let row = 2; row < height - 2; row++) {
        const width = Math.floor(row * .23 + (row % 4) * .42);
        rect(x - width, base - height + row, width * 2 + 1, 1, color);
      }
    }
    for (let x = 2; x < 358; x += 3) {
      const base = 72 + Math.round(Math.sin(x / 19) * 2);
      tree(x, base, 7 + Math.floor(random() * 12), palette.needles);
    }

    // Lake and broken reflections.
    rect(0, 78, 360, 18, palette.water);
    rect(38, 96, 284, 4, palette.water);
    rect(86, 100, 193, 3, palette.water);
    for (let i = 0; i < 180; i++) {
      const y = 79 + Math.floor(random() * 23);
      const x = 12 + random() * 336;
      rect(x, y, 2 + random() * 10, 1, i % 3 ? palette.ripple : palette.snow);
    }
    for (let i = 0; i < 14; i++) {
      rect(222 + (random() - .5) * (12 + i), 79 + i, 3 + random() * 8, 1, palette.glow);
    }
    // Banks frame the open water around the mascot.
    for (const [x, y, width] of [[0, 73, 103], [8, 77, 105], [26, 81, 66], [260, 73, 100], [251, 77, 102], [278, 81, 61]]) {
      rect(x, y, width, 3, palette.bank);
      rect(x + 3, y - 1, width - 7, 1, palette.grass);
    }
    for (const x of [9, 18, 28, 39, 51, 63, 85, 96, 265, 276, 289, 302, 315, 329, 341, 351]) {
      const base = 74 + Math.floor(random() * 3);
      tree(x, base, 15 + Math.floor(random() * 24), palette.forest);
    }

    // A lookout cabin, dock and reeds.
    rect(61, 65, 23, 11, palette.roof);
    rect(62, 65, 19, 10, palette.cabin);
    rect(78, 56, 3, 8, palette.roof);
    for (let y = 0; y < 10; y++) {
      rect(71 - y * 1.3, 56 + y, 3 + y * 2.6, 1, palette.roof);
      if (y % 3 === 0) rect(71 - y * 1.3, 56 + y, 3 + y, 1, palette.snow);
    }
    rect(65, 68, 4, 4, palette.window);
    rect(74, 67, 4, 8, palette.roof);
    rect(85, 78, 22, 2, palette.bank);
    for (const x of [86, 94, 103]) rect(x, 79, 1, 5, palette.roof);
    for (const baseX of [16, 36, 91, 269, 320, 343]) {
      for (let i = 0; i < 7; i++) {
        const x = baseX + random() * 10;
        const height = 2 + random() * 5;
        rect(x, 84 - height, 1, height, palette.grass);
      }
    }
    // Small birds in the open sky.
    for (const [x, y] of [[133, 25], [141, 22], [147, 26], [280, 31]]) {
      rect(x, y, 2, 1, palette.ridge);
      rect(x + 2, y + 1, 2, 1, palette.ridge);
      rect(x + 4, y, 2, 1, palette.ridge);
    }

    // Fade the painted pixels directly. Canvas compositing works in the
    // desktop WebView without relying on CSS mask-composite support.
    context.save();
    context.globalCompositeOperation = "destination-in";
    const horizontal = context.createLinearGradient(0, 0, 360, 0);
    horizontal.addColorStop(0, "transparent");
    horizontal.addColorStop(.08, "#000");
    horizontal.addColorStop(.92, "#000");
    horizontal.addColorStop(1, "transparent");
    context.fillStyle = horizontal;
    context.fillRect(0, 0, 360, 110);
    const vertical = context.createLinearGradient(0, 0, 0, 110);
    vertical.addColorStop(0, "transparent");
    vertical.addColorStop(.05, "#000");
    vertical.addColorStop(.88, "#000");
    vertical.addColorStop(1, "transparent");
    context.fillStyle = vertical;
    context.fillRect(0, 0, 360, 110);
    context.restore();
  }, [night]);
  return (
    <div className="mascot-scene">
      <canvas className="landscape" width="360" height="110" ref={canvas} aria-hidden="true" />
      <MascotButton />
    </div>
  );
}
