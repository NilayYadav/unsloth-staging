import { Dialog } from "radix-ui";
import { useState } from "react";
import { createRoot } from "react-dom/client";
import { copyToClipboard as real } from "@/lib/copy-to-clipboard";
import { copyToClipboard as patched } from "@/lib/copy-to-clipboard-patched";

const show = async (where: string, name: string, copy: (t: string) => Promise<boolean>) => {
  const saved = document.execCommand.bind(document);
  let raw: unknown = "not called";
  document.execCommand = (...a: [string]) => (raw = saved(...a)) as boolean;
  const result = await copy(`${where}-${name}-LINK`);
  document.execCommand = saved;
  document.title = JSON.stringify({ where, name, result, execCommandReturned: raw, isSecureContext });
};
const Buttons = ({ where }: { where: string }) => (
  <p>
    <button id={`${where}-real`} onClick={() => show(where, "real", real)}>Copy with the PR helper</button>{" "}
    <button id={`${where}-patched`} onClick={() => show(where, "patched", patched)}>Copy with the suggested fix</button>
  </p>
);
function App() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Buttons where="page" />
      <button id="open" onClick={() => setOpen(true)}>Open the modal dialog</button>
      <Dialog.Root open={open} onOpenChange={setOpen}>
        <Dialog.Portal>
          <Dialog.Content style={{ position: "fixed", top: 80, left: 80, background: "#fff", border: "1px solid #888", padding: 24 }}>
            <Dialog.Title>Custom app</Dialog.Title>
            <Dialog.Description>Same modal primitive as Settings</Dialog.Description>
            <Buttons where="dialog" />
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
