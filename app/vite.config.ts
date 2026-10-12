import react from "@vitejs/plugin-react";
import { resolve } from "node:path";
import { defineConfig } from "vite";

// base "./" so the built index.html loads from file:// inside Electron; avatar.html is the secretary's preview page
export default defineConfig({
  base: "./",
  plugins: [react()],
  server: { port: 5173, strictPort: true },
  build: { rollupOptions: { input: { main: resolve(__dirname, "index.html"), avatar: resolve(__dirname, "avatar.html") } } },
});
