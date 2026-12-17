import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  optimizeDeps: { include: ["hls.js/light"] },
  server: {
    host: "127.0.0.1",
    port: 5186,
    strictPort: true,
    proxy: {
      "/api": {
        target: process.env.API_ORIGIN || "http://127.0.0.1:8100",
        changeOrigin: false,
      },
    },
  },
});
