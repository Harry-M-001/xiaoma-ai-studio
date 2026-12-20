/* 小马AI工坊 PWA service worker
 *
 * 目标只有一个：**离线时至少能把壳页面打开**，而不是浏览器那只恐龙。
 * 所以缓存策略很克制：
 * - 页面导航：先网络（保证发版后立刻拿到新 bundle 引用），失败才回缓存里的 index.html；
 * - 带 hash 的静态产物与图标：缓存优先，文件名一变就是新请求；
 * - `/api/`、`/media/`、`/media-thumb/`：一律不缓存——收片数据与成片必须新鲜，
 *   离线时宁可报错，也不能拿旧数据冒充「刚出的片子」。
 */

const CACHE = "xm-shell-v1";
const CORE = [
  "/",
  "/index.html",
  "/manifest.json",
  "/icon-192.png",
  "/icon-512.png",
  "/icon-maskable-512.png",
  "/apple-touch-icon.png",
];

/** 装不上时也不能让安装流程挂住：每一项单独 try。 */
async function precache(cache) {
  await Promise.all(
    CORE.map(async (url) => {
      try {
        const res = await fetch(url, { cache: "reload" });
        if (res.ok) await cache.put(url, await offlineSafe(res));
      } catch {
        /* 单个资源失败不影响其余 */
      }
    })
  );
  // 再抓一次首页，把这一次构建的 hash 资源一并收进离线包
  try {
    const res = await fetch("/", { cache: "reload" });
    if (!res.ok) return;
    const html = await res.clone().text();
    await cache.put("/index.html", await offlineSafe(res));
    const urls = new Set();
    const re = /(?:src|href)="(\/assets\/[^"]+)"/g;
    let m;
    while ((m = re.exec(html))) urls.add(m[1]);
    await Promise.all(
      Array.from(urls).map(async (url) => {
        try {
          const asset = await fetch(url, { cache: "reload" });
          if (asset.ok) await cache.put(url, await offlineSafe(asset));
        } catch {
          /* 同上 */
        }
      })
    );
  } catch {
    /* 离线安装：只留 CORE 里已经拿到的那些 */
  }
}

/**
 * 存进 Cache 之前去掉 `Content-Encoding` / `Content-Length`。
 *
 * 后端会对 HTML/JS/CSS 手动 gzip（见 `main.py` 的 `_gzip_asset`），而 fetch 拿到的
 * body 已经是解压后的；把带 `Content-Encoding: gzip` 的响应原样塞回缓存，
 * 再取出来时浏览器可能**再解压一次**，表现是离线打开白屏。这两个头必须一起去掉。
 */
async function offlineSafe(res) {
  const headers = new Headers(res.headers);
  headers.delete("content-encoding");
  headers.delete("content-length");
  const body = await res.clone().blob();
  return new Response(body, {
    status: res.status,
    statusText: res.statusText,
    headers,
  });
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    (async () => {
      const cache = await caches.open(CACHE);
      await precache(cache);
      await self.skipWaiting();
    })()
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      const keys = await caches.keys();
      await Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)));
      await self.clients.claim();
    })()
  );
});

function offlinePage() {
  const html = `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>小马AI工坊 · 离线</title>
<style>
  :root { color-scheme: light dark; }
  body { margin: 0; min-height: 100vh; display: grid; place-items: center;
    font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif;
    background: #f6f7f9; color: #172033; }
  .card { text-align: center; padding: 32px 24px; max-width: 320px; }
  .logo { width: 56px; height: 56px; margin: 0 auto 16px; border-radius: 16px;
    display: grid; place-items: center; color: #fff; font-weight: 700; font-size: 24px;
    background: linear-gradient(135deg, #7c3aed, #ec4899); }
  h1 { font-size: 17px; margin: 0 0 8px; }
  p { margin: 0; font-size: 13px; line-height: 1.7; color: #667085; }
  @media (prefers-color-scheme: dark) {
    body { background: #12151c; color: #e6e9f2; }
    p { color: #8b93a6; }
  }
</style></head>
<body><div class="card"><div class="logo">马</div>
<h1>暂时离线</h1>
<p>壳页面还没缓存到本机。联网后打开一次，之后就能离线进入。</p>
</div></body></html>`;
  return new Response(html, {
    headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" },
  });
}

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;

  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  // 数据与成片不做缓存：收片页最常见的错误就是「看到了昨天的片子」
  if (
    url.pathname.startsWith("/api/") ||
    url.pathname.startsWith("/media/") ||
    url.pathname.startsWith("/media-thumb/")
  ) {
    return;
  }

  if (req.mode === "navigate") {
    event.respondWith(
      (async () => {
        try {
          const res = await fetch(req);
          if (res.ok) {
            const cache = await caches.open(CACHE);
            await cache.put("/index.html", await offlineSafe(res));
          }
          return res;
        } catch {
          const cache = await caches.open(CACHE);
          return (await cache.match("/index.html")) || (await cache.match("/")) || offlinePage();
        }
      })()
    );
    return;
  }

  if (url.pathname.startsWith("/assets/") || CORE.includes(url.pathname)) {
    event.respondWith(
      (async () => {
        const cache = await caches.open(CACHE);
        const hit = await cache.match(req);
        if (hit) return hit;
        try {
          const res = await fetch(req);
          if (res.ok) await cache.put(req, await offlineSafe(res));
          return res;
        } catch {
          return hit || Response.error();
        }
      })()
    );
  }
});
