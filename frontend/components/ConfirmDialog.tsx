"use client";

import { useEffect, useRef } from "react";

type Props = {
  open: boolean;
  title: string;
  message: string;
  confirmLabel: string;
  onConfirm: () => void;
  onCancel: () => void;
};

export default function ConfirmDialog({ open, title, message, confirmLabel, onConfirm, onCancel }: Props) {
  const ref = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  return (
    <dialog
      ref={ref}
      aria-labelledby="confirm-title"
      aria-describedby="confirm-message"
      onCancel={(e) => { e.preventDefault(); onCancel(); }}
      className="m-auto w-[min(92vw,26rem)] rounded-[2rem] border border-ink/15 bg-paper p-6 text-ink shadow-xl backdrop:bg-ink/40"
    >
      <h2 id="confirm-title" className="text-2xl">{title}</h2>
      <p id="confirm-message" className="mt-2 max-h-[50vh] overflow-y-auto whitespace-pre-line text-sm text-muted">{message}</p>
      <div className="mt-6 flex justify-end gap-2">
        <button type="button" onClick={onCancel}
          className="rounded-full border border-ink/25 px-5 py-2 text-sm text-ink hover:bg-sage-soft">Cancel</button>
        <button type="button" onClick={onConfirm}
          className="rounded-full bg-ink px-5 py-2 text-sm text-mist hover:bg-ink/85">{confirmLabel}</button>
      </div>
    </dialog>
  );
}
