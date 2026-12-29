import { useEffect, useRef, type ReactNode } from "react";
import { Bot, ChevronDown, X } from "lucide-react";

export function Feather() {
  return (
    <svg className="feather" viewBox="0 0 54 66" aria-hidden="true">
      <path
        fill="currentColor"
        d="M3 65c-2 0-3-1-2-5C5 42 19 22 42 9 27 15 13 28 7 39 8 23 23 4 44 1c8-1 10 3 7 10-2 5-6 10-12 14l6-1c-4 7-9 10-18 12l8 1c-3 5-8 9-15 11-7 2-10 6-14 14-1 2-1 3-3 3Z"
      />
    </svg>
  );
}

export function Llama() {
  return (
    <svg
      viewBox="0 0 26 26"
      aria-hidden="true"
      fill="none"
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
      strokeWidth="1.55"
    >
      <path d="M3 23C1 13 4 7 13 7s12 6 10 16M6 9C4 1 10 0 10 7M16 7c0-7 6-6 4 2M6 19v-4c0-3 3-4 7-4s7 1 7 4v4M11 19q2-3 4 0m-3 0 1 1 1-1m-1 1v2M10 21q3 2 6 0" />
      <circle cx="9" cy="16" r="1" fill="currentColor" />
      <circle cx="17" cy="16" r="1" fill="currentColor" />
    </svg>
  );
}

type Choice = {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: string[];
  disabled?: boolean;
  placeholder?: string;
  provider?: boolean;
};
export function Select({
  label,
  value,
  onChange,
  options,
  disabled,
  placeholder,
  provider,
}: Choice) {
  return (
    <div className={"select" + (provider ? " provider-select" : "")}>
      {provider && (value === "Ollama" ? <Llama /> : <Bot />)}
      <select
        aria-label={label}
        disabled={disabled}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      >
        {placeholder && <option value="">{placeholder}</option>}
        {options.map((option) => (
          <option key={option} value={option}>
            {option}
          </option>
        ))}
      </select>
      <ChevronDown />
    </div>
  );
}

export function ModelInput({ label, value, onChange, options, disabled, placeholder }: Choice) {
  const list = useRef<HTMLDetailsElement>(null);
  const input = useRef<HTMLInputElement>(null);
  return (
    <div
      className="model-input"
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node) && list.current)
          list.current.open = false;
      }}
      onKeyDown={(e) => {
        if (e.key === "Escape" && list.current) list.current.open = false;
      }}
    >
      <input
        aria-label={label}
        autoComplete="off"
        ref={input}
        disabled={disabled}
        placeholder={placeholder}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
      <details ref={list}>
        <summary
          role="button"
          aria-label="Model choices"
          onClick={(e) => {
            if (disabled) e.preventDefault();
          }}
        >
          <ChevronDown />
        </summary>
        <div className="popup options">
          {options.map((model) => (
            <button
              type="button"
              key={model}
              onClick={() => {
                onChange(model);
                list.current!.open = false;
                input.current?.focus();
              }}
            >
              {model}
            </button>
          ))}
          {!options.length && <small>Type a model ID or use Configure to discover models.</small>}
        </div>
      </details>
    </div>
  );
}

export function Dialog({
  title,
  close,
  children,
}: {
  title: string;
  close: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    ref.current?.showModal();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label={title}
      onCancel={close}
      onClick={(e) => {
        if (e.target === ref.current) close();
      }}
    >
      <section>
        <header>
          <h2>{title}</h2>
          <button aria-label="Close" className="bare" onClick={close}>
            <X />
          </button>
        </header>
        {children}
      </section>
    </dialog>
  );
}
