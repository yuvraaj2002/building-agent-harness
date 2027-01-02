import React, { useId } from 'react'

// Match the desktop mascot's resting face: two glossy eyes, no mouth.
export default function MascotEyes() {
  const id = useId()
  return <svg viewBox="0 0 100 100" aria-hidden="true">
    <defs><radialGradient id={id} cx="40%" cy="25%">
      <stop stopColor="#503441"/><stop offset="1" stopColor="#241620"/>
    </radialGradient></defs>
    <g className="eyes">
      <g fill={`url(#${id})`}>
        <ellipse cx="36" cy="50" rx="5.05" ry="6.6"/>
        <ellipse cx="59" cy="50" rx="5.05" ry="6.6"/>
      </g>
      <g fill="#fff5df">
        <circle cx="34.5" cy="47" r="1"/>
        <circle cx="57.5" cy="47" r="1"/>
      </g>
    </g>
  </svg>
}
