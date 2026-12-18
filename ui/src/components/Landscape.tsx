import { MascotButton } from "./HarnessMascot";

// The landing page's deterministic stars and layered mountain silhouette.
export function Landscape() {
  const night = true;
  const colors = night
    ? ["#38271f", "#211711", "#121211", "#0e0d0b", "#090806"]
    : ["#f4e4d5", "#edd6c2", "#e6cbb5", "#f1e4d8", "#faf9f6"];
  return (
    <div className="mascot-scene mountain-scene" data-night={night}>
      <svg className="mountain-landscape" viewBox="0 0 1440 640" preserveAspectRatio="none" aria-hidden="true">
        {night && Array.from({ length: 160 }, (_, i) =>
          <circle key={i} cx={i * 719.13 % 1440} cy={i * i * 3.73 % 450}
            r={i % 4 === 0 ? 1.1 : .65} fill="white" opacity={.2 + i % 6 / 12} />
        )}
        {night ? <g fill="#ecc071" opacity=".32">
          <path d="M1102 110a27 27 0 1 0 30 35 23 23 0 0 1-30-35Z"/>
          <path d="m270 115 2 5 5 2-5 2-2 5-2-5-5-2 5-2Z"/>
        </g> : <g fill="#f4c994" opacity=".3">
          <circle cx="1090" cy="148" r="35"/>
        </g>}
        <g fill="none" stroke={night ? "#ecc071" : "#d9bda6"} strokeWidth="1" opacity=".12">
          {Array.from({length: 7}, (_, i) =>
            <path key={i} d={`M${90+i*177} ${170+i%3*26}q40-12 90-2t100-3`}/>
          )}
        </g>
        {colors.map((color, i) => {
          const points = Array.from({ length: 361 }, (_, j) => {
            const y = 315 + i * 46 + 140 * Math.sin(j * Math.PI / 360)
              + 27 * Math.sin(j / 24 + i * 7) + 12 * Math.sin(j / 6 + i) + 5 * Math.sin(j * 7.8 + i);
            return j * 4 + "," + y.toFixed(1);
          });
          return <polygon key={color} points={"0,640 " + points.join(" ") + " 1440,640"} fill={color} />;
        })}
        <g fill="none" stroke={night ? "#ecc071" : "#c49d7d"} strokeWidth=".8" opacity={night ? ".09" : ".12"}>
          {Array.from({length: 24}, (_, i) => {
            const x = i * 63;
            const y = 420 + 60 * Math.sin(i * .6);
            return <path key={i} d={`M${x} ${y}l14 17 9-8 26 27`}/>;
          })}
        </g>
        <g fill={night ? "#12110f" : "#ddc9b7"} opacity={night ? ".8" : ".32"}>
          {Array.from({length: 72}, (_, i) => {
            const x = i * 21;
            const y = 555 + 35 * Math.sin(i * .19);
            const h = 8 + i * 17 % 24;
            return <path key={i} d={`M${x} ${y-h}l${-h*.32} ${h*.7}h${h*.16}l${-h*.12} ${h*.3}h${h*.56}l${-h*.12} ${-h*.3}h${h*.16}Z`}/>;
          })}
        </g>
      </svg>
      <MascotButton />
    </div>
  );
}
