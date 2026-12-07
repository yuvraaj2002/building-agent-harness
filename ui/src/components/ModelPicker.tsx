import { useEffect, useId, useRef, useState } from "react";
import { Check, ChevronDown } from "lucide-react";
import { MODEL_OPTIONS } from "../config";

export function ModelPicker({
  model,
  disabled,
  onChange,
}: {
  model: string;
  disabled: boolean;
  onChange: (model: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const items = useRef<(HTMLButtonElement | null)[]>([]);
  const listId = useId();
  const options = MODEL_OPTIONS.some((option) => option.id === model)
    ? MODEL_OPTIONS
    : [...MODEL_OPTIONS, { id: model, label: model }];
  const selectedIndex = options.findIndex((option) => option.id === model);
  const selected = options[selectedIndex];
  const visible = open && !disabled;

  useEffect(() => {
    if (!visible) return;
    const outside = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [visible]);
  useEffect(() => {
    if (visible) items.current[active]?.focus();
  }, [visible, active]);

  const show = (index = selectedIndex) => {
    setActive(index);
    setOpen(true);
  };
  const choose = (value: string) => {
    setOpen(false);
    trigger.current?.focus();
    if (value !== model) onChange(value);
  };

  return (
    <div
      className="model-menu"
      ref={root}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null))
          setOpen(false);
      }}
    >
      <button
        type="button"
        className="model-picker"
        ref={trigger}
        aria-label={`Select model: ${selected.label}`}
        aria-haspopup="listbox"
        aria-expanded={visible}
        aria-controls={visible ? listId : undefined}
        disabled={disabled}
        onClick={() => (visible ? setOpen(false) : show())}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            show(event.key === "ArrowUp" ? options.length - 1 : selectedIndex);
          }
        }}
      >
        <span className="model-dot" />
        <span className="model-picker-label">{selected.label}</span>
        <ChevronDown
          size={12}
          className={visible ? "model-chevron-open" : ""}
        />
      </button>
      {visible && (
        <div className="model-menu-popup">
          <div className="model-menu-heading">
            Model<span>Ollama</span>
          </div>
          <div
            role="listbox"
            aria-label="Choose a model"
            id={listId}
            onKeyDown={(event) => {
              if (event.key === "Escape") {
                event.preventDefault();
                event.stopPropagation();
                setOpen(false);
                trigger.current?.focus();
              } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
                event.preventDefault();
                setActive(
                  (index) =>
                    (index +
                      (event.key === "ArrowDown" ? 1 : -1) +
                      options.length) %
                    options.length,
                );
              } else if (event.key === "Home" || event.key === "End") {
                event.preventDefault();
                setActive(event.key === "Home" ? 0 : options.length - 1);
              } else if (event.key.length === 1 && /[a-z]/i.test(event.key)) {
                const index = options.findIndex((option) =>
                  option.label
                    .toLowerCase()
                    .startsWith(event.key.toLowerCase()),
                );
                if (index >= 0) {
                  event.preventDefault();
                  setActive(index);
                }
              }
            }}
          >
            {options.map((option, index) => (
              <button
                type="button"
                role="option"
                key={option.id}
                aria-selected={option.id === model}
                tabIndex={index === active ? 0 : -1}
                ref={(node) => {
                  items.current[index] = node;
                }}
                className="model-menu-option"
                onFocus={() => setActive(index)}
                onClick={() => choose(option.id)}
              >
                <span className="model-option-copy">
                  <span>{option.label}</span>
                  <span className="model-option-id">{option.id}</span>
                </span>
                {option.id === model && (
                  <Check size={15} className="model-option-check" />
                )}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
