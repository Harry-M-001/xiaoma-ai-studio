import { defineConfig } from "@playwright/test";

/**
 * 浏览器冒烟：只跑一条主链路（自由画布 → 打开画布 → 镜头工作台）。
 *
 * 不做「自动起服务」：本地开发可能已经开着 8787，自动起会撞端口；
 * 由运行者（或 CI）先把后端起好，再用 `E2E_BASE_URL` 指过去。
 */
export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://127.0.0.1:8787",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
});
