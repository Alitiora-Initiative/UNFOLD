import { pathToFileURL } from "node:url";

const amp = `${String.fromCharCode(38)}amp;`;
const lt = `${String.fromCharCode(38)}lt;`;
const gt = `${String.fromCharCode(38)}gt;`;
const quot = `${String.fromCharCode(38)}quot;`;

export function escapeHtml(value) {
  return value.replaceAll("&", amp).replaceAll("<", lt).replaceAll(">", gt).replaceAll('"', quot);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  process.stdout.write(escapeHtml(process.argv[2] ?? ""));
}