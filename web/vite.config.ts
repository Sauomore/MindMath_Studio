import { fileURLToPath } from "node:url";

import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

/**
 * 前端产物直接输出到 Python 包内，使「开发时路径」与「PyInstaller 冻结后路径」
 * 完全一致（都是 mindmath/web_dist），从根上避免 §10.2 描述的「装完就缺文件」。
 */
const OUT_DIR = fileURLToPath(new URL("../src/mindmath/web_dist", import.meta.url));

export default defineConfig({
  plugins: [react()],
  // 由本地 HTTP 服务或 file:// 加载，必须用相对路径
  base: "./",
  build: {
    // KaTeX 打包后约 580 KB；本地应用无网络传输成本，放宽阈值即可
    chunkSizeWarningLimit: 900,
    outDir: OUT_DIR,
    emptyOutDir: true,
    sourcemap: false,
    target: "es2022",
  },
  server: {
    port: 5173,
    strictPort: true,
    // 开发时把 API 代理到本机后端（python -m mindmath --web）
    proxy: {
      "/api": {
        target: "http://127.0.0.1:5000",
        changeOrigin: false,
      },
    },
  },
});
