import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// base "./" so the built index.html loads from file:// inside Electron
export default defineConfig({ base: "./", plugins: [react()], server: { port: 5173, strictPort: true } });
