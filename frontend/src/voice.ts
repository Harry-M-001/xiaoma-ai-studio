/**
 * 语音输入（Web Speech API）的最小封装。
 *
 * 只有一件事要守住：**它是个可选的输入方式，不能成为主流程的前置条件**。
 * 因此这里不抛异常、不阻塞渲染，不支持时只把 `supported` 置为 false，
 * 调用方照常显示文本框；识别失败也只给一句可读的话，用户继续打字即可。
 */

import { useCallback, useEffect, useRef, useState } from "react";

type RecognitionResultLike = {
  readonly isFinal: boolean;
  readonly 0: { readonly transcript: string };
  readonly length: number;
};

type RecognitionEventLike = Event & {
  readonly resultIndex: number;
  readonly results: { readonly length: number; readonly [i: number]: RecognitionResultLike };
};

type RecognitionErrorLike = Event & { readonly error?: string };

interface RecognitionLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  start: () => void;
  stop: () => void;
  abort: () => void;
  onresult: ((e: RecognitionEventLike) => void) | null;
  onerror: ((e: RecognitionErrorLike) => void) | null;
  onend: (() => void) | null;
}

type RecognitionCtor = new () => RecognitionLike;

/** 浏览器实现名不统一：Chrome/Edge 走 webkit 前缀，Safari 15+ 两者皆有。 */
function recognitionCtor(): RecognitionCtor | null {
  const w = window as unknown as {
    SpeechRecognition?: RecognitionCtor;
    webkitSpeechRecognition?: RecognitionCtor;
  };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

function errorText(err?: string): string {
  switch (err) {
    case "not-allowed":
    case "service-not-allowed":
      return "没有麦克风权限，可直接打字";
    case "no-speech":
      return "没听到声音，再试一次或直接打字";
    case "network":
      return "语音服务连不上，可直接打字";
    case "aborted":
      return "";
    default:
      return "语音输入不可用，可直接打字";
  }
}

/**
 * 边听边把结果交给 `onText`（包含临时结果），说完自动停。
 * 返回的 `toggle` 就是那颗麦克风按钮要调的东西。
 */
export function useVoiceInput(onText: (text: string) => void) {
  const [supported] = useState(() => recognitionCtor() !== null);
  const [listening, setListening] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const recRef = useRef<RecognitionLike | null>(null);
  // 回调每次渲染都可能换：用 ref 让识别实例始终调用最新那个。
  const onTextRef = useRef(onText);
  onTextRef.current = onText;

  const stop = useCallback(() => {
    recRef.current?.stop();
  }, []);

  const start = useCallback(() => {
    const Ctor = recognitionCtor();
    if (!Ctor) {
      setError("当前浏览器不支持语音输入，可直接打字");
      return;
    }
    setError(null);
    const rec = new Ctor();
    rec.lang = "zh-CN";
    rec.continuous = false;
    rec.interimResults = true;
    rec.onresult = (e) => {
      let text = "";
      for (let i = 0; i < e.results.length; i += 1) {
        text += e.results[i][0]?.transcript ?? "";
      }
      const trimmed = text.trim();
      if (trimmed) onTextRef.current(trimmed);
    };
    rec.onerror = (e) => {
      setError(errorText(e.error) || null);
      setListening(false);
    };
    rec.onend = () => setListening(false);
    recRef.current = rec;
    try {
      rec.start();
      setListening(true);
    } catch {
      // 连续点两下麦克风会走到这里（实例仍在运行）：不是错误，别吓用户
      setError(null);
    }
  }, []);

  const toggle = useCallback(() => {
    if (listening) stop();
    else start();
  }, [listening, start, stop]);

  useEffect(
    () => () => {
      recRef.current?.abort();
      recRef.current = null;
    },
    []
  );

  return { supported, listening, error, start, stop, toggle };
}
