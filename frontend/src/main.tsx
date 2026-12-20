import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import "./styles.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);

// PWA：只在构建产物里注册（开发模式注册会缓存模块，热更新会变得很奇怪）。
// 注册失败不影响任何功能——离线能力是加分项，不是前提。
if (import.meta.env.PROD && "serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {
      /* 装不上就算了：在线照常使用 */
    });
  });
}
