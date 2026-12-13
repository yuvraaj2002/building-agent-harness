import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

export default function WorkspaceMarkdown({ content, path, onOpen }: {
  content: string;
  path: string;
  onOpen: (path: string) => void;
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
              const documentPath = path.split("/").map(encodeURIComponent).join("/");
              try {
                const url = new URL(href, `https://workspace.invalid/${documentPath}`);
                if (url.origin === "https://workspace.invalid" && url.pathname !== "/") {
                  onOpen(decodeURIComponent(url.pathname.slice(1)));
                }
              } catch {
                // Keep the current preview if the document links to a malformed path.
              }
            }}>{children}</a>;
          },
          img: ({ src, alt, title }) => typeof src === "string" && /^https?:\/\//i.test(src)
            ? <img src={src} alt={alt ?? ""} title={title} loading="lazy" referrerPolicy="no-referrer" />
            : <span>{alt}</span>,
          table: ({ children }) => <div className="workspace-markdown-table"><table>{children}</table></div>,
        }}>{content}</ReactMarkdown>
      </div>
    </article>
  );
}
