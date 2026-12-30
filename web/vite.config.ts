import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// The built page is part of the Python package, so that using it doesn't need Node.js.
export default defineConfig({
  plugins: [react()],
  build: {
    outDir: "../src/repointel/web",
    emptyOutDir: true,
    assetsDir: "",
    modulePreload: false,
    rollupOptions: { output: { entryFileNames: "app.js", assetFileNames: "app[extname]" } },
  },
  test: { environment: "jsdom", globals: true },
});
