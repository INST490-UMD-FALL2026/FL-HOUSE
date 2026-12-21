import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [
    react(),
    {
      name: "font-preload",
      transformIndexHtml: {
        order: "pre",
        handler(html) {
          return html.replace(
            "</head>",
            '<link rel="preload" as="font" type="font/woff2" href="/src/assets/fonts/SourceSans3-variable.woff2" crossorigin="anonymous">\n</head>',
          );
        },
      },
    },
  ],
  base: "./",
  build: { outDir: "dist", assetsDir: "static", sourcemap: false },
});
