import type { EditorOption } from "../../api/types";

interface EditorIconProps {
  id: EditorOption["id"];
  size?: number;
  className?: string;
}

export function EditorIcon({ id, size = 16, className }: EditorIconProps) {
  const classes = className ? `editor-icon ${className}` : "editor-icon";

  switch (id) {
    case "vscode":
      return (
        <svg
          width={size}
          height={size}
          viewBox="0 0 100 100"
          fill="none"
          className={classes}
          data-editor-icon={id}
          aria-hidden="true"
        >
          <path
            d="M96.46 10.76 75.86.84a6.25 6.25 0 0 0-7.13 1.21L2.94 62.03a4.17 4.17 0 0 0 .01 6.17l5.39 4.9a4.17 4.17 0 0 0 5.33.24L93.36 12.9a2.71 2.71 0 0 1 4.35 2.16v-.24a6.25 6.25 0 0 0-1.25-4.06Z"
            fill="#0065A9"
          />
          <path
            d="M96.46 89.24 75.86 99.16a6.25 6.25 0 0 1-7.13-1.21L2.94 37.97a4.17 4.17 0 0 1 .01-6.17l5.39-4.9a4.17 4.17 0 0 1 5.33-.24L93.36 87.1a2.71 2.71 0 0 0 4.35-2.16v.24a6.25 6.25 0 0 1-1.25 4.06Z"
            fill="#007ACC"
          />
          <path
            d="M75.86 99.16a6.25 6.25 0 0 1-7.13-1.21 3.65 3.65 0 0 0 6.22-2.58V4.63a3.65 3.65 0 0 0-6.22-2.58 6.25 6.25 0 0 1 7.13-1.21l20.6 9.92A6.25 6.25 0 0 1 100 16.39v67.22a6.25 6.25 0 0 1-3.54 5.63l-20.6 9.92Z"
            fill="#1F9CF0"
          />
        </svg>
      );

    case "cursor":
      return (
        <svg
          width={size}
          height={size}
          viewBox="0 0 24 24"
          fill="none"
          className={classes}
          data-editor-icon={id}
          aria-hidden="true"
        >
          <path
            d="M12 24 22.4 18 12 12 1.6 18 12 24Z"
            fill="currentColor"
            fillOpacity="0.38"
          />
          <path
            d="M22.4 18V6L12 0v12l10.4 6Z"
            fill="currentColor"
            fillOpacity="0.52"
          />
          <path
            d="M12 0 1.6 6v12L12 12V0Z"
            fill="currentColor"
            fillOpacity="0.68"
          />
          <path
            d="M22.4 6 12 24V12l10.4-6Z"
            fill="currentColor"
            fillOpacity="0.96"
          />
          <path
            d="M22.4 6 12 12 1.6 6h20.8Z"
            fill="currentColor"
            fillOpacity="0.22"
          />
        </svg>
      );

    case "zed":
      return (
        <svg
          width={size}
          height={size}
          viewBox="0 0 24 24"
          fill="none"
          className={classes}
          data-editor-icon={id}
          aria-hidden="true"
        >
          <path
            d="M2.5 3.5a1 1 0 0 1 1-1h15.2v2H4.5v11.2h-2V3.5Z"
            fill="#084CCF"
          />
          <path
            d="M21.5 20.5a1 1 0 0 1-1 1H5.3v-2h14.2V8.3h2v12.2Z"
            fill="#084CCF"
          />
          <path
            d="M19.3 2.5h2.2L4.7 21.5H2.5L19.3 2.5Z"
            fill="#084CCF"
          />
          <path
            d="M7.2 7.2h6v1.8H9v3H7.2V7.2Z"
            fill="#3B82F6"
          />
          <path
            d="M16.8 16.8h-6V15H15v-3h1.8v4.8Z"
            fill="#3B82F6"
          />
        </svg>
      );

    case "windsurf":
      return (
        <svg
          width={size}
          height={size}
          viewBox="0 0 24 24"
          fill="none"
          className={classes}
          data-editor-icon={id}
          aria-hidden="true"
        >
          <path
            d="M10.4 5.2c2.2-.5 4.2.3 5.8 2l3.7 3.9"
            stroke="#14B8A6"
            strokeWidth="2.9"
            strokeLinecap="round"
          />
          <path
            d="M5.6 8.8c2.8-.7 5.4.3 7.6 2.6l4.6 4.9"
            stroke="#09B6A2"
            strokeWidth="2.9"
            strokeLinecap="round"
          />
          <path
            d="M4.1 14.2c2.1-.5 4.1.2 5.7 1.9l2.8 3"
            stroke="#14B8A6"
            strokeWidth="2.9"
            strokeLinecap="round"
          />
        </svg>
      );
  }
}
