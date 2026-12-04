import { expect, test } from "@playwright/test";

/**
 * 主链路冒烟：自由画布 → 打开画布 → 镜头工作台。
 *
 * 测试自己用接口建一张画布（只有一段正文，不需要任何模型），再从界面走进去：
 * 这样不依赖本机是否接了模型、也不产生模型费用，磁盘空着也能跑。
 */
test("画布能打开，镜头工作台能弹出", async ({ page, request }) => {
  const name = `E2E 冒烟 ${Date.now()}`;
  const created = await request.post("/api/projects", {
    data: { name, description: "自动化冒烟，可删" },
  });
  expect(created.ok()).toBeTruthy();
  const { id } = await created.json();

  const saved = await request.put(`/api/canvas/${id}`, {
    data: {
      nodes: [
        {
          id: "sb",
          type: "text",
          position: { x: 60, y: 60 },
          data: {
            prompt: "### 镜头1 | 全景 | 缓慢推近 | 4s\n- 画面：测试画面\n- 台词：小焰：你好",
            nodeType: "text",
          },
        },
      ],
      edges: [],
      viewport: {},
      baseRevision: 0,
    },
  });
  expect(saved.ok()).toBeTruthy();

  await page.goto("/");
  await page.getByText("自由画布", { exact: true }).first().click();

  const card = page.locator(".project-card", { hasText: name }).first();
  await expect(card).toBeVisible();
  await card.getByRole("button", { name: "打开画布" }).click();

  // 画布工具栏的「镜头台」
  const entry = page.getByText("镜头台", { exact: true });
  await expect(entry).toBeVisible({ timeout: 20_000 });
  await entry.click();

  // 这张画布还没有逐镜节点，工作台应当如实说「还没有镜头」，而不是白屏
  await expect(page.getByText("镜头工作台", { exact: true })).toBeVisible();
  await expect(page.getByText("还没有镜头", { exact: true })).toBeVisible();
});
