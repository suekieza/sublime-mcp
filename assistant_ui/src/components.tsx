import { useEffect, useRef, type ReactNode } from "react";
import { ChevronDown, Code, Search, WandSparkles, X } from "lucide-react";

export const actions = [
  ["Explain", Code],
  ["Review", Search],
  ["Refactor", WandSparkles],
] as const;

export function Logo() {
  return (
    <svg className="logo" aria-hidden="true" viewBox="0 0 28 32">
      <path fill="#e78a12" d="M2 9 26 16V24L2 17Z" />
      <path fill="#ffac2a" d="M2 8 26 1V9L2 16ZM2 23 26 16V24L2 31Z" />
    </svg>
  );
}

export function Picker({
  label,
  value,
  options,
  select,
}: {
  label: string;
  value: string;
  options: string[];
  select: (value: string) => void;
}) {
  return (
    <label className="picker">
      <span>{label}</span>
      <span className="select">
        <select aria-label={label} value={value} onChange={(event) => select(event.target.value)}>
          {options.map((item) => (
            <option key={item}>{item}</option>
          ))}
        </select>
        <ChevronDown />
      </span>
    </label>
  );
}

export function Modal({
  title,
  close,
  children,
}: {
  title: string;
  close: () => void;
  children: ReactNode;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  return (
    <dialog
      ref={dialog}
      aria-label={title}
      onCancel={close}
      onClick={(e) => {
        if (e.target === dialog.current) close();
      }}
    >
      <div className="modal-body">
        <header>
          <strong>{title}</strong>
          <button className="icon" aria-label="Close" onClick={close}>
            <X />
          </button>
        </header>
        {children}
      </div>
    </dialog>
  );
}
