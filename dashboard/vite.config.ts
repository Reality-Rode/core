import { lstatSync, readFileSync, realpathSync } from "node:fs";
import path from "node:path";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import notesPlugin from "./server/notesPlugin";
import liveDataPlugin from "./server/liveDataPlugin";
import authoringPlugin from "./server/authoringPlugin";
import bugReportPlugin from "./server/bugReportPlugin";
import projectBoardPlugin from "./server/projectBoardPlugin";
import showcasePlugin from "./server/showcasePlugin";
import samplePlugin from "./server/samplePlugin";

const themeScript = "assets/theme.js";

export default defineConfig({
  // Never copy local exports into a distributable build.
  build: { copyPublicDir: false },
  plugins: [
    react(), tailwindcss(), notesPlugin(), bugReportPlugin(), liveDataPlugin(), authoringPlugin(), projectBoardPlugin(), showcasePlugin(), samplePlugin(),
    {
      name: "dashboard-theme-startup",
      transformIndexHtml() {
        return [{ tag: "script", attrs: { src: "/" + themeScript }, injectTo: "head-prepend" }];
      },
      generateBundle() {
        this.emitFile({
          type: "asset",
          fileName: themeScript,
          source: readFileSync(path.join(__dirname, themeScript)),
        });
      },
    },
    {
      name: "public-brand-assets",
      apply: "build",
      generateBundle() {
        for (const fileName of ["favicon.svg", "reality-rode-logo.png", "reality-rode-mark.png"]) {
          const asset = path.join(realpathSync(__dirname), "public", fileName);
          const stat = lstatSync(asset);
          if (!stat.isFile() || stat.nlink !== 1 || realpathSync(asset) !== asset) {
            throw new Error("Expected a regular branding asset in the public directory");
          }
          this.emitFile({ type: "asset", fileName, source: readFileSync(asset) });
        }
      },
    },
  ],
  resolve: { alias: { "@": path.resolve(__dirname, "src") } },
  server: {
    host: process.env.RR_DASHBOARD_HOST || "127.0.0.1",
    port: 5173,
    strictPort: true,
  },
});
