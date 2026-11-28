import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development the React app runs on :5173 and Django on :8000.
// The proxy forwards any request starting with /api to Django, so the browser
// thinks both are the same site and I don't have to fight with CORS locally.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": "http://localhost:8000",
    },
  },
});
