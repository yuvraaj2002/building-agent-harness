import { useEffect, useRef } from "react";

/** Automatic decorative light around the corners; never handles user input. */
export function InteractiveTexture() {
  const layer = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const element = layer.current;
    if (!element) return;
    const motion = window.matchMedia("(prefers-reduced-motion: no-preference)");
    let frame = 0;
    let lastTime = 0;
    let phase = Math.PI / 4;
    let running = false;

    const draw = (time: number) => {
      if (!running) return;
      if (lastTime && time - lastTime < 32) {
        frame = requestAnimationFrame(draw);
        return;
      }
      const delta = lastTime ? Math.min(time - lastTime, 100) : 33;
      lastTime = time;
      phase = (phase + delta * Math.PI * 2 / 36_000) % (Math.PI * 2);
      // A rounded rectangle keeps the light near edges and corners, out of the center.
      const edge = (value: number) => Math.sign(value) * Math.pow(Math.abs(value), 0.3);
      element.style.setProperty("--glow-x", `${(50 + 48 * edge(Math.cos(phase))).toFixed(2)}%`);
      element.style.setProperty("--glow-y", `${(50 + 48 * edge(Math.sin(phase))).toFixed(2)}%`);
      frame = requestAnimationFrame(draw);
    };
    const stop = () => {
      running = false;
      delete element.dataset.active;
      cancelAnimationFrame(frame);
      frame = 0;
      lastTime = 0;
    };
    const start = () => {
      if (!motion.matches || document.hidden) {
        stop();
        return;
      }
      if (running) return;
      running = true;
      element.dataset.active = "true";
      frame = requestAnimationFrame(draw);
    };
    document.addEventListener("visibilitychange", start);
    motion.addEventListener("change", start);
    start();
    return () => {
      stop();
      document.removeEventListener("visibilitychange", start);
      motion.removeEventListener("change", start);
    };
  }, []);

  return <div ref={layer} className="interactive-texture" aria-hidden="true" />;
}
