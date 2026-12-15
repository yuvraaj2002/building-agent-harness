import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

function resolveWorkspacePath(reference: string, documentPath: string): string | undefined {
  const documentUrl = documentPath.split("/").map(encodeURIComponent).join("/");
  try {
    const url = new URL(reference, `https://workspace.invalid/${documentUrl}`);
    if (url.origin !== "https://workspace.invalid" || url.pathname === "/") return undefined;
    return decodeURIComponent(url.pathname.slice(1));
  } catch {
    return undefined;
  }
}

export default function WorkspaceMarkdown({ content, path, onOpen, imageUrl }: {
  content: string;
  path: string;
  onOpen: (path: string) => void;
  imageUrl: (path: string) => string;
}) {
  return (
    <article className="workspace-markdown-scroll" tabIndex={0} aria-label={`Markdown preview of ${path}`}>
      <div className="workspace-markdown-document">
        <ReactMarkdown remarkPlugins={[remarkGfm]} skipHtml components={{
          a: ({ href, children }) => {
            if (!href) return <>{children}</>;
            if (href.startsWith("#")) return <a href={href}>{children}</a>;
            if (/^(?:[a-z][a-z\d+.-]*:|\/\/)/i.test(href)) {
              return <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>;
            }
            return <a href={href} onClick={(event) => {
              event.preventDefault();
              const target = resolveWorkspacePath(href, path);
              if (target) onOpen(target);
            }}>{children}</a>;
          },
          img: ({ src, alt, title }) => {
            if (typeof src !== "string") return <span>{alt}</span>;
            if (/^https?:\/\//i.test(src)) {
              return <img src={src} alt={alt ?? ""} title={title} loading="lazy" referrerPolicy="no-referrer" />;
            }
            const target = resolveWorkspacePath(src, path);
            return target
              ? <img src={imageUrl(target)} alt={alt ?? ""} title={title} loading="lazy" />
              : <span>{alt}</span>;
          },
          table: ({ children }) => <div className="workspace-markdown-table"><table>{children}</table></div>,
        }}>{content}</ReactMarkdown>
      </div>
    </article>
  );
}
