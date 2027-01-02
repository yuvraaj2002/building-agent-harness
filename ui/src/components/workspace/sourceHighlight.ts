import { common, createLowlight } from "lowlight";

const highlighter = createLowlight(common);
type SyntaxNode = ReturnType<typeof highlighter.highlight>["children"][number];

interface SourceToken {
  text: string;
  className?: string;
}

export function sourceLines(path: string, source: string): SourceToken[][] {
  const name = path.split("/").at(-1)?.toLowerCase() ?? "";
  const extension = name.includes(".") ? name.split(".").at(-1) ?? "" : "";
  const language = name === "dockerfile" ? "dockerfile"
    : name === "makefile" ? "makefile"
    : extension === "tsx" ? "typescript"
    : extension === "jsx" || extension === "mjs" || extension === "cjs" ? "javascript"
    : extension;
  const lines: SourceToken[][] = [[]];

  function append(text: string, className?: string) {
    const parts = text.split("\n");
    parts.forEach((part, index) => {
      if (index > 0) lines.push([]);
      if (part) lines[lines.length - 1].push({ text: part, className });
    });
  }

  function visit(node: SyntaxNode, parentClass?: string) {
    if (node.type === "text") {
      append(node.value, parentClass);
    } else if (node.type === "element") {
      const classes = node.properties.className;
      const className = Array.isArray(classes) ? classes.join(" ") : undefined;
      node.children.forEach((child) => visit(child, className || parentClass));
    }
  }

  const normalized = source.replace(/\r\n/g, "\n");
  if (language && highlighter.registered(language)) {
    try {
      const tree = highlighter.highlight(language, normalized);
      tree.children.forEach((node) => visit(node));
      return lines;
    } catch {
      // A grammar failure should leave the file readable.
      lines.length = 1;
      lines[0] = [];
    }
  }
  append(normalized);
  return lines;
}
