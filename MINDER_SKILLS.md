# MINDER — Built-in skills and how the AI works

This file describes the built-in tool set in the current `main` branch. It is a source-code inventory, not a promise that every model/provider can use every tool on every machine.

## How MINDER's AI works

MINDER is an orchestration layer around a language model; it is not a model trained from scratch and the model does not receive unrestricted access to Windows.

1. **Input.** The user types a message or speaks. In voice mode, the selected speech-to-text (STT) provider transcribes audio. Push-to-talk and text remain available without a wake word.
2. **Context.** MINDER builds the request from its system instructions, current time/platform, the recent conversation, a small relevant memory summary, and the tool declarations that the selected engine can support.
3. **Reasoning.** The selected large language model (LLM) interprets the request. It can answer directly, ask for clarification, or return a structured tool/function call. The model chooses from the tools MINDER has exposed; it does not execute operating-system commands by itself.
4. **Permission and execution.** MINDER validates and dispatches the requested tool. Actions that are destructive, sensitive, external or consequential show a human approval panel with the target and review details. If approval cannot be obtained, protected actions fail closed. Some low-risk actions can run without a prompt.
5. **Observation and follow-up.** The tool returns a result (including failure or unverified status). That result is fed back to the model so it can explain what happened or decide on a next step. MINDER should not claim success merely because it issued a command.
6. **Output.** In voice mode, the selected text-to-speech (TTS) provider speaks the answer. In text mode, the answer is shown in the HUD/transcript.
7. **Memory.** Long-term memory is stored locally in the MINDER data area. A compact core is included in future context; less frequently used entries can be searched with `recall_memory`. Session summaries are persisted separately. Memory is not a substitute for the full conversation log.

### Engine and provider choices

- **MY OWN SETUP / provider pipeline (default):** STT → selected LLM → tools → selected TTS. LLM, STT and TTS are configured independently. Text-only use does not require microphone transcription or spoken output.
- **Gemini Live:** an optional mode selected explicitly by the user. It combines live audio, model response and tool calls in one service session.
- The provider pipeline supports local endpoints such as Ollama/LM Studio and hosted OpenAI-compatible services, plus a separate native Anthropic Messages API provider using a Claude Developer API key. The actual models shown depend on each provider's live catalogue and configuration. Anthropic uses its own tool, image and streaming protocol.
- A provider failure does not authorize a silent switch to Gemini or another vendor. Tool calling and vision depend on the chosen model's capabilities; unsupported tools are withheld or the engine reports that the capability is unavailable.
- On an 8 GB RAM PC, a hosted LLM is the practical starting point. Large local models are not required. Local Whisper/Piper options can consume additional RAM and may require model downloads.

## Built-in skills

The current source declares **25 built-in tools**: 8 core assistant tools and 17 bundled actions. The selected engine may expose fewer when its tool/vision limits require it. User-approved plugins can add more.

### Core assistant tools (8)

1. **`system_status`** — reports system metrics such as CPU, RAM, GPU load, CPU temperature, uptime and process count, where the platform exposes them.
2. **`screen_process`** — captures the display or webcam and asks a vision-capable model to analyze the image. It is only available when the selected engine supports vision.
3. **`close_camera`** — closes the active camera view.
4. **`manage_monitor`** — adds, lists or removes topics for daily background monitoring and alerts.
5. **`shutdown_jarvis`** — closes the MINDER assistant when explicitly requested.
6. **`save_memory`** — stores a useful fact in local long-term memory.
7. **`recall_memory`** — searches stored personal facts and project context.
8. **`undo`** — reverses a supported recent MINDER action or lists available undo operations.

### Bundled action tools (17)

9. **`open_app`** — launches an installed application or supported application URI and reports whether launch could be verified.
10. **`computer_settings`** — controls supported system settings and window/display behaviors, including volume, brightness, Wi-Fi, dark mode, fullscreen, restart and shutdown. High-impact changes require approval.
11. **`computer_control`** — interacts with the desktop: click, type, hotkeys, scroll, focus windows, screenshots and related screen actions. Risky input requires approval.
12. **`browser_control`** — controls supported browser sessions: navigate/search, tabs, click/type, forms, page text, screenshots, history navigation and browser selection. Sensitive actions require approval; active/local URI schemes are blocked.
13. **`web_search`** — searches the web, news and prices, and supports broader research modes. Search provider behavior follows the selected engine.
14. **`file_controller`** — lists, creates, reads, writes, finds, copies, moves, renames and deletes files/folders, with collision checks, approvals and supported undo safeguards.
15. **`file_processor`** — processes user-selected or uploaded files, including images, PDFs, text, spreadsheets, JSON/XML, code, audio, video, archives and presentations. Running code and risky archive operations require review.
16. **`code_helper`** — writes, edits, explains, runs or builds code files in supported user workspaces. Existing-file replacement and code execution require review.
17. **`dev_agent`** — performs larger project-level build/improve workflows in a selected project folder, with reviewed commands and bounded workspace access.
18. **`desktop_control`** — manages wallpapers and supported desktop organization/list/statistics operations.
19. **`reminder`** — schedules a timed reminder through the operating system's task scheduler.
20. **`send_message`** — prepares and sends messages through supported apps after the user approves the exact platform, recipient and full message. WhatsApp has a verification driver; other desktop-typing routes may only report an unverified result.
21. **`game_updater`** — handles supported Steam/Epic game listing, install/update status and scheduling workflows. Install/update/scheduler actions require approval; native account/profile/library choices remain with the user.
22. **`video_player`** — controls supported local media playback.
23. **`youtube_video`** — finds, plays and retrieves information or summaries for YouTube videos.
24. **`weather_report`** — provides a weather report for a requested location.
25. **`flight_finder`** — searches Google Flights and can save a flight-options report.

## What changes the available skill set?

- A provider/model with no function-calling support cannot reliably use the full action set. Some local models have smaller tool budgets; MINDER prioritizes core tools and may omit extras.
- Screen analysis requires a vision-capable LLM and the corresponding permission/tool path.
- Browser automation requires the browser runtime and supported browser integration. Local apps and accounts must already exist on the PC.
- Some actions are platform-specific. Windows is the primary acceptance target; code paths for macOS/Linux are not proof of physical support there.
- Plugins are separate from the 25 built-ins. They are off by default and require inspection plus approval of the exact source hash before execution.

## Honest limitations

- The model can make mistakes, misunderstand a request or choose the wrong tool. Human approval is essential for consequential actions.
- A tool may be unavailable because a dependency, browser, provider capability, permission or account is missing.
- CI tests use synthetic audio, mocked services and a Windows runner. They do not prove real microphone/speaker behavior, live API credentials, app focus, native dialogs or the user's Windows 11 desktop.
- Automatic voice barge-in and a genuine custom “Hey MINDER” wake-word model are not complete. The inherited “Hey Jarvis” detector remains disabled.
- MINDER is an assistant application, not an autonomous unrestricted computer operator.
