# Local-first Claims Matrix — T03

**Status:** claims audit for packaging and brand copy. Nothing here is a promise about a future build.
**Date:** 2026-11-12
**Rule:** a claim may be used only at the status shown. “Target” claims are gated on T02/T06 landing and being verified in the build; they may not appear on a public board or landing page before that.

---

## 1. What the product actually does at the execution baseline

| Fact | Evidence | Consequence for copy |
|---|---|---|
| The app is a local FastAPI server plus a browser UI on the same machine | `app/server.py`, `run_server.py` | “本机运行” is true |
| Mic input is handled by the **browser** Web Speech API | `web/app.js:774` (`window.SpeechRecognition \|\| window.webkitSpeechRecognition`) | audio may be processed by the browser vendor's cloud; **do not claim audio never leaves the machine yet** |
| Interviewer speech is synthesised by **edge-tts** (a cloud service) and cached locally | `app/tts.py:1`, `app/tts.py:18` (`data/audio`) | the interviewer's lines are sent to Microsoft's TTS service; the resulting audio is cached on disk |
| Sessions and reports are stored in local SQLite | `app/db.py:18-20` (`data/mirror.db`) | “记录存在本机” is true |
| The API key is stored in `data/settings.json` on the machine | `app/server.py:31`, `web/index.html:189` | “Key 只保存在本机” is true |
| The LLM call goes to the OpenAI-compatible provider the user configured | `app/engine.py`, `web/index.html:176-192` | the user's answer text leaves the machine for follow-ups and scoring; say so |
| No account, no cloud database, no payment | repository-wide | “不用注册” is true |
| T02/T06 will add local Whisper with in-memory audio | bundle decisions D-22; not in this baseline | future claim, gated |

## 2. Claims matrix

| # | Claim (Chinese) | Status | Approved wording | Never say | Dependency |
|---|---|---|---|---|---|
| 1 | 不用注册，没有云端账号 | **TRUE NOW** | 「不用注册，也没有云端账号。」 | — | — |
| 2 | API Key 只保存在本机 | **TRUE NOW** | 「Key 只保存在本机。」 | 「Key 加密保存在云端」 | — |
| 3 | 面试记录和复盘存在本机 | **TRUE NOW** | 「面试记录存在本机，随时可以导出。」 | 「自动云备份」 | — |
| 4 | 模型用你自己的 Key，费用直接付给模型服务商 | **TRUE NOW** | 「模型用你自己的 Key，费用直接付给模型服务商，我们不抽成。」 | 「免费无限练」（模型调用仍要付费） | — |
| 5 | 录音只在本机转写，不上传 | **TARGET — after T02/T06** | 「录音只在本机转写，不上传。」 | 「录音绝不上传」（当前不成立） | local Whisper verified |
| 6 | 本机 Whisper 转写，模型缺失会明确提示 | **TARGET — after T02/T06** | 「本机 Whisper 转写；模型没装会明确提示，不会悄悄切到云端。」 | 「永远离线可用」 | T02/T06 |
| 7 | 逐字稿不会离开这台电脑 | **FALSE** | — | 「你的回答不会有任何人看到」 | the answer text is sent to the configured LLM for follow-ups and scoring |
| 8 | 面试官语音由本机合成 | **FALSE** | 「面试官语音由在线语音服务合成，合成结果缓存在本机。」 | 「全本地语音」 | edge-tts is a cloud service |
| 9 | 100% 离线可用 | **FALSE** unless the user runs a local model | — | 「100% 离线」「完全离线」 | LLM + TTS are network calls |
| 10 | 没有任何人能看到你的数据 | **TOO ABSOLUTE** | 「音频默认只在本机；回答文字只发给你自己配置的模型服务。」 | 「绝对安全」「没人能看到」 | — |
| 11 | 你的录音不会落盘保存 | **TARGET — after T02/T06** | 「录音只在内存里转写，不落盘。」 | 「录音已加密存储」 | D-22 (audio stays in memory) |
| 12 | 数据可以随时删除 | **PARTIAL** | 「数据在 `data/` 目录里，删掉目录就删掉了。」 | 「一键彻底删除，不可恢复」 | no dedicated delete UI today |

## 3. The one-paragraph honest version

> 这是一个跑在你电脑上的面试练习器：不用注册，没有云端账号，记录和 Key 都在本机。
> 你的回答文字会发送给你自己配置的模型服务，用来追问和评分；面试官的声音由在线语音服务合成，合成结果缓存在本机。
> 等本机 Whisper 落地后，录音也会只在本机转写。

This paragraph is the source of truth for T08 copy. Shorten it, but do not strengthen it.

## 4. Packaging use per route

| Route | Safe lead claim | Claim to avoid at launch |
|---|---|---|
| A — tool | 不用注册；记录在本机；模型用你自己的 Key | 录音不上传（until T02/T06) |
| B — coach | 一对一节奏；报告可带走；不评判 | 保证提升 / 保证通过 |
| C — archive | 记录在你自己的电脑里，可以导出 | 云端同步 / 自动备份 |

## 5. B2B / campus variant

- The product is single-user desktop software. A campus/team licence means installing it on lab or staff machines, **not** a central dashboard.
- Do not promise central management, SSO, or admin reporting — none of it exists.
- A campus deployment can honestly say: no student accounts, no cloud database, records stay on the machine.
- DPA/security questionnaires: answer with the architecture above, not with marketing language.

## 6. Review rule

Any new brand copy that mentions privacy, locality, or data must be checked against this table. If a claim is not in the “Approved wording” column, it does not ship.
