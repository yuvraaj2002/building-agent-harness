import { pathIconSource } from "./pathIconSource";

export function WorkspacePathIcon({ path, size = 15 }: { path: string; size?: number }) {
  return <img className="workspace-path-icon" src={pathIconSource(path)} width={size} height={size} alt="" draggable={false} />;
}
