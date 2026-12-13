import { copyFile, mkdir } from "node:fs/promises";
import { build } from "esbuild";

const root = process.cwd();
await build({
  absWorkingDir: root,
  entryPoints: ["static/terminal.js"],
  outfile: "static/terminal.bundle.js",
  bundle: true,
  format: "iife",
  platform: "browser",
  target: ["chrome120"],
  minify: true,
  legalComments: "none",
  sourcemap: false,
});
await mkdir("static/vendor", { recursive: true });
await copyFile(
  "node_modules/@xterm/xterm/css/xterm.css",
  "static/vendor/xterm.css",
);
console.log("Built the offline xterm.js terminal bundle and stylesheet.");
