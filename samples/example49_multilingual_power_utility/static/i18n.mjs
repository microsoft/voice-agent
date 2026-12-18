export const LOCALES = ["zh-HK", "zh-CN", "en"];
export const LANGUAGE_NAMES = { "zh-HK": "廣東話", "zh-CN": "普通话", en: "English" };
export const LANGUAGE_TAGS = { "zh-HK": "粵", "zh-CN": "普", en: "EN" };
const storageKey = "harbour-power-demo.locale.v1";

export const words = {
  "zh-HK": {
    brand: "港灣電力示範", sample: "語音 Agent 範例", language: "介面語言", welcome: "你好，有咩可以幫到你？",
    title: "電費、搬屋、停電，\n開口問就得。", popular: "熱門問題", tap: "撳一下，由示範來電人讀出",
    assistant: "港灣電力語音助理", follow: "接住可以問", followHint: "揀一種語言，繼續傾",
    followEarly: "撳一下即時打斷回覆", start: "開始通話", startDemo: "開始離線預覽", mute: "靜音",
    unmute: "取消靜音", end: "結束", idle: "揀個問題，或者開始通話直接講。", connecting: "連線中…",
    caller: "示範來電人講緊…", thinking: "諗緊…", listening: "聆聽中…", answering: "回覆中…",
    playing: "播放回覆中…", ready: "可以直接講，或者揀個追問。", muted: "已靜音",
    micPending: "等緊咪高峰授權，都可以先揀問題。", micDenied: "未能開咪，仍然可以揀問題。",
    ended: "通話已結束。", you: "你", example: "示範來電", interrupted: "示範問題已被你打斷",
    captionError: "未能產生字幕", turnFailed: "呢輪回覆未完成，可以再問一次。",
    error: "通話中斷，請重新開始。", needAudio: "未有示範錄音：請先執行 build_question_audio.py。",
    knowledge: "知識庫", demoNote: "離線預覽：只顯示知識庫文字，冇錄音、冇 Azure。",
    privacy: "虛構公司示範 · 所有資料均為合成，唔會辦理申請、收款或查閱賬戶。",
    disclosure: "示範問題由合成語音讀出；答案由 AI 即時生成，可能有錯。",
  },
  "zh-CN": {
    brand: "港湾电力示范", sample: "语音 Agent 示例", language: "界面语言", welcome: "你好，有什么可以帮你？",
    title: "电费、搬家、停电，\n开口问就行。", popular: "热门问题", tap: "点一下，由示例来电人朗读",
    assistant: "港湾电力语音助手", follow: "接下来可以问", followHint: "选一种语言，继续聊",
    followEarly: "点击立即打断回答", start: "开始通话", startDemo: "开始离线预览", mute: "静音",
    unmute: "取消静音", end: "结束", idle: "选一个问题，或者开始通话直接说。", connecting: "连接中…",
    caller: "示例来电人正在说…", thinking: "正在思考…", listening: "正在聆听…", answering: "正在回答…",
    playing: "播放回答中…", ready: "可以直接说，或者选一个追问。", muted: "已静音",
    micPending: "等待麦克风授权，也可以先选问题。", micDenied: "麦克风不可用，仍然可以选问题。",
    ended: "通话已结束。", you: "你", example: "示例来电", interrupted: "示例问题已被你打断",
    captionError: "未能生成字幕", turnFailed: "这一轮回答没有完成，可以再问一次。",
    error: "通话中断，请重新开始。", needAudio: "还没有示例录音：请先运行 build_question_audio.py。",
    knowledge: "知识库", demoNote: "离线预览：只显示知识库文字，没有录音和 Azure。",
    privacy: "虚构公司演示 · 所有信息均为合成，不办理申请、收款或查询账户。",
    disclosure: "示例问题由合成语音朗读；答案由 AI 实时生成，可能有误。",
  },
  en: {
    brand: "Harbour Power Demo", sample: "Voice Agent sample", language: "Interface", welcome: "Hello, how can I help?",
    title: "Bills, moving, power cuts —\njust ask.", popular: "Popular questions", tap: "Tap to hear a sample caller",
    assistant: "Harbour Power voice assistant", follow: "Ask next", followHint: "Pick a language to continue",
    followEarly: "Tap to interrupt the answer", start: "Start call", startDemo: "Start offline preview", mute: "Mute",
    unmute: "Unmute", end: "End", idle: "Pick a question, or start a call and speak.", connecting: "Connecting…",
    caller: "Sample caller speaking…", thinking: "Thinking…", listening: "Listening…", answering: "Answering…",
    playing: "Playing answer…", ready: "Speak, or pick a follow-up.", muted: "Muted",
    micPending: "Waiting for microphone permission; you can still pick questions.",
    micDenied: "Microphone unavailable; you can still pick questions.",
    ended: "Call ended.", you: "You", example: "Sample caller", interrupted: "You interrupted the sample question",
    captionError: "Caption unavailable", turnFailed: "That answer did not finish. Please ask again.",
    error: "The call stopped. Please start again.", needAudio: "No sample audio yet: run build_question_audio.py first.",
    knowledge: "Knowledge", demoNote: "Offline preview: knowledge text only, no audio and no Azure.",
    privacy: "Fictional company · all data is synthetic; no applications, payments or account access.",
    disclosure: "Sample questions use synthetic speech; answers are generated live by AI and may be wrong.",
  },
};

export function readLocale(storage = () => globalThis.localStorage) {
  try {
    const value = storage().getItem(storageKey);
    return LOCALES.includes(value) ? value : "zh-HK";
  } catch {
    return "zh-HK";
  }
}

export function saveLocale(locale, storage = () => globalThis.localStorage) {
  if (!LOCALES.includes(locale)) throw new RangeError("Unsupported interface language.");
  try {
    storage().setItem(storageKey, locale);
  } catch {
    // Private browsing can block storage; the choice still applies to this page.
  }
}
