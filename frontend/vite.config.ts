import { defineConfig } from "vite";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// Dev only: /api is proxied to the FastAPI backend on :8016, so the
// browser sees one origin (no CORS in dev). In production the API
// base comes from VITE_API_URL (see src/lib/client.ts).
export default defineConfig({
  plugins: [react(), tailwindcss()],
  // BoardUI components import through "@/..." (Batch 4 port).
  resolve: {
    alias: {
      "@": fileURLToPath(new URL("./src", import.meta.url)),
    },
  },
  server: {
    port: 5173,
    proxy: {
      "/api": "http://localhost:8016",
    },
  },
  // Preview (production build) proxies the API the same way, so
  // Lighthouse measures the real app against the real backend.
  preview: {
    port: 4173,
    proxy: {
      "/api": "http://localhost:8016",
    },
  },
  /* Round 7: split the heavy vendor deps out of the entry chunk.
   * The lazy() split alone barely moved the entry (974 kB vs 1014)
   * because Sparkline — statically imported by every ProjectCard —
   * also uses Recharts, so Rollup kept it in the entry. Pulling
   * recharts + framer-motion into their own chunks drops the entry
   * well under the 500 kB warning; the chunks still load on first
   * paint (Sparkline renders immediately), so there is no visual
   * change — just smaller, separately cached files.
   * Batch 8: Sparkline + ResponseBarChart are hand-rolled now, so
   * Recharts only loads on the detail page / Analytics tab; the
   * React vendor chunk splits out for long-lived caching. */
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes("node_modules/recharts")) return "recharts";
          if (id.includes("node_modules/framer-motion")) {
            return "framer-motion";
          }
          if (
            /node_modules\/(react|react-dom|react-router|react-router-dom|scheduler)\//.test(
              id,
            )
          ) {
            return "react";
          }
          return undefined;
        },
      },
    },
  },
});
