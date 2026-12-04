// Vite configuration.
//
// `/api` is proxied to the backend so the browser talks to one origin in
// development. MEDNAV_API_TARGET overrides the backend URL and MEDNAV_UI_PORT the
// dev server port when the defaults (8000, 5173) are taken.
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    port: Number(process.env.MEDNAV_UI_PORT ?? 5173),
    strictPort: true,
    proxy: {
      "/api": {
        target: process.env.MEDNAV_API_TARGET ?? "http://localhost:8000",
        changeOrigin: true,
      },
    },
  },
});
