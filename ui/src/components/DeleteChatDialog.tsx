import { useEffect, useRef, useState } from "react";
import { Trash2, X } from "lucide-react";

export function DeleteChatDialog({
  title,
  kind = "chat",
  onDelete,
  onClose,
}: {
  title: string;
  kind?: "chat" | "workspace";
  onDelete: () => Promise<boolean>;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [deleting, setDeleting] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);
  return (
    <dialog
      ref={dialog}
      className="settings-dialog delete-chat-dialog"
      aria-labelledby="delete-chat-title"
      onCancel={(event) => {
        event.preventDefault();
        if (!deleting) onClose();
      }}
    >
      <div className="dialog-heading">
        <div>
          <span className="eyebrow">{kind === "workspace" ? "WORKSPACE" : "CONVERSATION"}</span>
          <h2 id="delete-chat-title">Delete this {kind}?</h2>
        </div>
        <button
          className="icon-button"
          disabled={deleting}
          onClick={onClose}
          aria-label="Close delete dialog"
        >
          <X size={17} />
        </button>
      </div>
      <p className="delete-chat-description">
        {kind === "workspace"
          ? `All chats, settings, and other Harness data for “${title}” will be permanently deleted. The workspace folder and its files will stay untouched.`
          : `“${title}” and its messages will be permanently deleted. Files in your workspace will stay untouched.`}
      </p>
      {failed && (
        <p className="field-error" role="alert">
          Could not delete this {kind}. A run may still be finishing; wait and try
          again.
        </p>
      )}
      <div className="dialog-footer">
        <button
          autoFocus
          className="secondary-button"
          disabled={deleting}
          onClick={onClose}
        >
          Cancel
        </button>
        <button
          className="danger-button"
          disabled={deleting}
          onClick={() => {
            setDeleting(true);
            setFailed(false);
            void onDelete()
              .then((deleted) => {
                if (deleted) onClose();
                else {
                  setFailed(true);
                  setDeleting(false);
                }
              })
              .catch(() => {
                setFailed(true);
                setDeleting(false);
              });
          }}
        >
          <Trash2 size={14} />
          {deleting ? "Deleting…" : `Delete ${kind}`}
        </button>
      </div>
    </dialog>
  );
}
