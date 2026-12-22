import { copyToClipboard as real } from "@/lib/copy-to-clipboard";
import { copyToClipboard as patched } from "@/lib/copy-to-clipboard-patched";
const out = document.getElementById("out")!;
const run = (name: string, copy: (t: string) => Promise<boolean>) => async () => {
  const saved = document.execCommand.bind(document);
  let raw: unknown = "not called";
  document.execCommand = (...a: [string]) => (raw = saved(...a)) as boolean;
  const result = await copy(`${name}-LINK`);
  document.execCommand = saved;
  out.textContent = JSON.stringify({ name, result, execCommandReturned: raw, isSecureContext, clipboardApi: typeof navigator.clipboard });
};
document.getElementById("real")!.addEventListener("click", run("REAL", real));
document.getElementById("patched")!.addEventListener("click", run("PATCHED", patched));
