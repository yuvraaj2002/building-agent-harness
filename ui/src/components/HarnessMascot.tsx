import { useState, type PointerEvent } from "react";
import type { RunPhase } from "../types";
import "../styles/mascot.css";

const reactions = ["delighted", "wink", "surprised"] as const;

function MascotFace() {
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

function followPointer(event: PointerEvent<HTMLButtonElement>) {
  if (event.pointerType !== "mouse" || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const { left, top, width, height } = event.currentTarget.getBoundingClientRect();
  const x = (event.clientX - left) / width - .5;
  const y = (event.clientY - top) / height - .5;
  const { style } = event.currentTarget;
  style.setProperty("--gaze-x", `${x * .095}em`);
  style.setProperty("--gaze-y", `${y * .065}em`);
  style.setProperty("--pitch", `${y * -22}deg`);
  style.setProperty("--yaw", `${x * 28}deg`);
}

export function MascotButton({ phase }: { phase?: RunPhase }) {
  const [reaction, setReaction] = useState(-1);
  return (
    <button
      type="button"
      className="harness-mascot mascot-button"
      data-phase={phase ?? "idle"}
      data-reaction={phase ? undefined : reactions[reaction]}
      aria-label="Play with the Harness mascot"
      aria-disabled={Boolean(phase)}
      title={phase ? "Harness is working" : "Click to say hi"}
      onClick={() => { if (!phase) setReaction(index => (index + 1) % reactions.length); }}
      onPointerMove={phase ? undefined : followPointer}
      onPointerLeave={(event) => {
        for (const property of ["--gaze-x", "--gaze-y", "--pitch", "--yaw"]) {
          event.currentTarget.style.removeProperty(property);
        }
        setReaction(-1);
      }}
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
