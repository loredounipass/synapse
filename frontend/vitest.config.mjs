import { defineConfig } from "vitest/config"
import react from "@vitejs/plugin-react"
import { existsSync } from "node:fs"
import { createRequire } from "node:module"
import path from "node:path"
import { fileURLToPath, pathToFileURL } from "node:url"

const requireFromReactPlugin = createRequire(import.meta.resolve("@vitejs/plugin-react"))
const { transformWithOxc } = await import(
  pathToFileURL(requireFromReactPlugin.resolve("vite")).href
)

const __filename = fileURLToPath(import.meta.url)
const __dirname = path.dirname(__filename)
const envPath = path.join(__dirname, ".env")
if (existsSync(envPath) && typeof process.loadEnvFile === "function") {
  process.loadEnvFile(envPath)
}

export default defineConfig({
  plugins: [
    {
      name: "treat-project-js-as-jsx",
      enforce: "pre",
      async transform(code, id) {
        const cleanId = id.split("?")[0]
        if (!cleanId.includes("node_modules") && cleanId.endsWith(".js")) {
          return transformWithOxc(code, id, {
            lang: "jsx",
            jsx: { runtime: "automatic" },
          })
        }
      },
    },
    react({
      include: /\.(jsx|js|tsx|ts)$/,
    }),
  ],
  oxc: {
    jsx: true,
  },
  test: {
    environment: "happy-dom",
    globals: true,
  },
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./"),
    },
  },
})
