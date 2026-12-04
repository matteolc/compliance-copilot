import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      // Keeps the SSE stream same-origin in dev; `changeOrigin` + no buffering.
      "/api": { target: "http://localhost:8000", changeOrigin: true },
    },
  },
});
