import path from "node:path";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import notesPlugin from "./server/notesPlugin";
import liveDataPlugin from "./server/liveDataPlugin";
import authoringPlugin from "./server/authoringPlugin";

export default defineConfig({
  plugins: [react(), tailwindcss(), notesPlugin(), liveDataPlugin(), authoringPlugin()],
  resolve: { alias: { "@": path.resolve(__dirname, "src") } },
  server: {
    host: process.env.RR_DASHBOARD_HOST || "127.0.0.1",
    port: 5173,
    strictPort: true,
  },
});
