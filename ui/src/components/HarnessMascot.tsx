import { useEffect, useRef, useState } from "react";
import type { RunPhase } from "../types";
import "../styles/mascot.css";

const reactions = ["delighted", "wink", "surprised"] as const;

export function MascotFace() {
  return (
    <span className="mascot-body" aria-hidden="true">
      <img className="mascot-shell" src="/harness-mascot.webp" alt="" draggable={false} />
      <span className="mascot-face">
        <span className="mascot-eye mascot-eye-left" />
        <span className="mascot-eye mascot-eye-right" />
        <span className="mascot-mouth" />
      </span>
    </span>
  );
}

export function MascotButton({ phase }: { phase?: RunPhase }) {
  const [reaction, setReaction] = useState(-1);
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const element = button.current;
    if (!element || phase) return;
    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    let frame = 0;
    let pointer: { x: number; y: number } | undefined;
    let x = 0;
    let y = 0;
    let previousTime = 0;
    const reset = () => {
      pointer = undefined;
      x = y = previousTime = 0;
      cancelAnimationFrame(frame);
      frame = 0;
      for (const property of ["--gaze-x", "--gaze-y", "--pitch", "--yaw"]) {
        element.style.removeProperty(property);
      }
    };
    const animate = (time: number) => {
      frame = 0;
      if (!pointer || motion.matches) return;
      const { left, top, width, height } = element.getBoundingClientRect();
      const dx = pointer.x - (left + width / 2);
      const dy = pointer.y - (top + height / 2);
      const distance = Math.max(Math.hypot(dx, dy), Math.max(width, height) * 2, 1);
      const targetX = dx / distance;
      const targetY = dy / distance;
      const elapsed = previousTime ? Math.min(time - previousTime, 50) : 16;
      previousTime = time;
      const blend = 1 - Math.exp(-elapsed / 85);
      x += (targetX - x) * blend;
      y += (targetY - y) * blend;
      const { style } = element;
      style.setProperty("--gaze-x", `${x * .0475}em`);
      style.setProperty("--gaze-y", `${y * .0325}em`);
      style.setProperty("--pitch", `${y * -11}deg`);
      style.setProperty("--yaw", `${x * 14}deg`);
      if (Math.abs(targetX - x) + Math.abs(targetY - y) > .001) {
        frame = requestAnimationFrame(animate);
      } else {
        previousTime = 0;
      }
    };
    const move = (event: globalThis.PointerEvent) => {
      if (event.pointerType !== "mouse" || motion.matches) return;
      pointer = { x: event.clientX, y: event.clientY };
      if (!frame) frame = requestAnimationFrame(animate);
    };
    window.addEventListener("pointermove", move, { passive: true });
    document.documentElement.addEventListener("pointerleave", reset);
    window.addEventListener("blur", reset);
    motion.addEventListener("change", reset);
    return () => {
      window.removeEventListener("pointermove", move);
      document.documentElement.removeEventListener("pointerleave", reset);
      window.removeEventListener("blur", reset);
      motion.removeEventListener("change", reset);
      reset();
    };
  }, [phase]);
  return (
    <button
      ref={button}
      type="button"
      className="harness-mascot mascot-button"
      data-phase={phase ?? "idle"}
      data-reaction={phase ? undefined : reactions[reaction]}
      aria-label="Play with the Harness mascot"
      aria-disabled={Boolean(phase)}
      title={phase ? "Harness is working" : "Click to say hi"}
      onClick={() => { if (!phase) setReaction(index => (index + 1) % reactions.length); }}
      onPointerLeave={() => setReaction(-1)}
      onBlur={() => setReaction(-1)}
    >
      <MascotFace />
    </button>
  );
}

export function MascotAvatar({ phase }: { phase?: RunPhase }) {
  return (
    <span className="harness-mascot mascot-avatar" data-phase={phase ?? "idle"} aria-hidden="true">
      <MascotFace />
    </span>
  );
}
