"use client";

import { AlertDialog, Dialog } from "radix-ui";
import { useRef, type ReactNode } from "react";
import { Button } from "./Button";

// The Radix primitives, wrapped the way shadcn/ui wraps them and styled only
// with this app's tokens (DESIGN.md, "Dialogs"). Radix supplies the parts that
// must not be hand-built: the focus trap, Escape and the page behind made
// inert.
//
// Focus going back to the button that opened the dialog is ours to do. Radix
// sends it to its own `Trigger`, and these dialogs have none: they are opened
// by the case's action buttons through `open`. Without this, closing a dialog
// left focus on nothing and the next Tab started from the top of the page.
function useFocusBack() {
  const opener = useRef<HTMLElement | null>(null);
  return {
    // Fires before focus moves into the dialog, so this is still the opener.
    onOpenAutoFocus: () => {
      opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    },
    onCloseAutoFocus: (event: Event) => {
      event.preventDefault();
      if (opener.current?.isConnected) opener.current.focus();
    },
  };
}

const SCRIM = "fixed inset-0 bg-scrim/50";
const PANEL =
  "fixed inset-x-4 top-1/2 mx-auto flex max-h-[32rem] max-w-[48ch] -translate-y-1/2 flex-col gap-4 rounded-panel border border-border bg-surface p-6 text-sm";

type Shared = { open: boolean; onOpenChange: (open: boolean) => void; title: string; description: string };

/** A dialog that asks for a choice. Clicking beside it, or Escape, closes it. */
export function ChoiceDialog({ open, onOpenChange, title, description, children }: Shared & { children: ReactNode }) {
  const focus = useFocusBack();
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className={SCRIM} />
        <Dialog.Content className={PANEL} {...focus}>
          <Dialog.Title className="text-lg">{title}</Dialog.Title>
          <Dialog.Description className="text-muted">{description}</Dialog.Description>
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

/** A dialog before something that cannot be taken back. It opens with the way
 *  out focused, and a click beside it does nothing. */
export function ConfirmDialog({
  open, onOpenChange, title, description, confirm, cancel, onConfirm,
}: Shared & { confirm: string; cancel: string; onConfirm: () => void }) {
  const focus = useFocusBack();
  return (
    <AlertDialog.Root open={open} onOpenChange={onOpenChange}>
      <AlertDialog.Portal>
        <AlertDialog.Overlay className={SCRIM} />
        <AlertDialog.Content className={PANEL} {...focus}>
          <AlertDialog.Title className="text-lg">{title}</AlertDialog.Title>
          <AlertDialog.Description className="text-muted">{description}</AlertDialog.Description>
          <div className="flex flex-wrap gap-2">
            <AlertDialog.Action asChild>
              <Button kind="primary" onClick={onConfirm}>{confirm}</Button>
            </AlertDialog.Action>
            <AlertDialog.Cancel asChild>
              <Button>{cancel}</Button>
            </AlertDialog.Cancel>
          </div>
        </AlertDialog.Content>
      </AlertDialog.Portal>
    </AlertDialog.Root>
  );
}
