import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import path from "path";
import tailwindcss from "@tailwindcss/vite";
import generateAppsPlugin from "./plugins/generate-app";

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  // Load env file based on mode
  const env = loadEnv(mode, process.cwd(), "");

  // Vitest shares this config; generating the hooks is no part of running tests (it would
  // rewrite generated sources as a side effect). Skip it.
  const isTest = mode === "test" || process.env.VITEST === "true";

  // Ports come from the env files (frontend/.env*, which in turn read the root .env when
  // `just` or `docker compose` export it). The `''` prefix passed to loadEnv above is what
  // makes non-VITE_ variables like FRONTEND_PORT visible here.
  const frontendPort = Number(env.FRONTEND_PORT) || 5173;

  return {
    // The container image serves the bundle from the backend under /newswitch/
    // (backend/newswitch/infra/http/frontend.py); `vite build --mode container` builds it
    // for that path. Every other mode (dev server, tests, release bundle) stays at the root.
    base: mode === "container" ? "/newswitch/" : "/",
    plugins: [
      react(),
      ...(isTest
        ? []
        : [
            generateAppsPlugin({
              apps: [
                {
                  key: "default", // We could use Imswitch here, but "default" is more generic and doesn't tie us to a specific app name
                  // The schemas of a complete microscope, exported by the backend
                  // (`just export-schemas`): what a running backend registers depends
                  // on its device configuration, the hooks must cover everything.
                  hooksSchemaPath: "schemas/implementations.json",
                  statesSchemaPath: "schemas/states.json",
                  locksSchemaPath: "schemas/locks.json",
                },
              ],
              baseDir: path.resolve(__dirname, "src/apps"),
              arkitektImportPath:
                env.VITE_ARKITEKT_IMPORT_PATH || "@/lib/arkitekt",
            }),
          ]),
      tailwindcss(),
    ],
    test: {
      environment: "jsdom",
      globals: true,
      // CSS is stubbed out in tests, `?raw` imports included. The stylesheets the
      // runtime Tailwind compiler for bloks reads (@arkitektio/bsx/tailwind) must be
      // real text, so these alone are processed.
      css: {
        include: [/tailwindcss\/(theme|utilities)\.css/, /src\/theme\.css/],
      },
      include: ["src/**/*.{test,spec}.{ts,tsx}"],
      // @arkitektio/bsx is processed like this app's own source: its runtime Tailwind
      // reads stylesheets as text (`?raw`) and its shadcn copies import CJS packages by name.
      server: { deps: { inline: ["@arkitektio/bsx"] } },
    },
    // Listen on every interface and accept any Host header, so the dev server is reachable
    // by hostname / LAN IP / tailscale name, not just localhost. This turns off Vite's
    // DNS-rebinding protection - fine for a lab dev server, don't expose it to the internet.
    server: {
      host: true,
      port: frontendPort,
      allowedHosts: true,
    },
    preview: {
      host: true,
      // No `port` on purpose: vite preview keeps its own default (4173) so it does not
      // collide with a dev server already listening on FRONTEND_PORT.
      allowedHosts: true,
    },
    resolve: {
      alias: [
        {
          find: "@",
          replacement: path.resolve(__dirname, "./src"),
        },
      ],
    },
  };
});
