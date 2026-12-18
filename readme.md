# MINDER — Personal Desktop Assistant

MINDER is a Windows-first desktop assistant adapted from [Mark LVI by FatihMakes](https://github.com/FatihMakes/Mark-LVI). This repository is an independent copy and adaptation, not a GitHub fork. The upstream attribution and **CC BY-NC 4.0** terms are preserved; see [LICENSE](LICENSE) before sharing or redistributing it. Commercial use is not permitted by that license.

## What MINDER is

MINDER is the user's personal desktop assistant: a Windows desktop app that listens and speaks, reasons through the LLM provider the user selected, operates supported desktop applications and browser workflows, helps with files and coding, and keeps inspectable long-term memory under the user's control. The window opens on **Chat**. A left rail switches Inicio, Chat, Voz, Proveedores, Herramientas, Skills, Memoria, Historial, Ajustes and Diagnóstico. Each section has a drawn icon and a text label. Panels use solid dark surfaces so the avatar does not show through the text. The avatar stays on Inicio and pauses while another section is visible. It has explicit approval gates for consequential actions. It is not a new operating system or a browser. The product identity is **MINDER**; legacy internal names such as `JarvisUI` and `JarvisLive` remain only for code compatibility.

> **Development status (2026-12-06 UTC):** GitHub Actions run #514 is green across Python 3.11–3.13, Windows regression and provider regression: 390 unit/safety tests passed on Windows (one POSIX-permission skip), and provider regression passed 137 checks. The run also covers the native Anthropic Messages request/stream/model-list adapter with mocked HTTP tests. Real Windows 11 hardware acceptance, live provider credentials, microphone/speaker workflows, OAuth providers, final visual polish and release packaging remain open. CI is automated Windows Server coverage, not acceptance on the target PC. See the [canonical MINDER product charter](MINDER_PRODUCT_CHARTER.md).

## AI architecture and built-in skills

See [MINDER_SKILLS.md](MINDER_SKILLS.md) for the complete inventory of the 25 built-in tools and an explanation of how the selected LLM reasons, requests tools, receives results, and responds. The model does not directly control Windows: MINDER validates and dispatches tool calls, and consequential actions require human approval.

## Current direction

- Personal assistant for Windows first; the inherited codebase also contains macOS and Linux paths.
- Voice input → language model → speech output, with text interaction as a fallback.
- Desktop automation, browser control, memory, undo and confirmation features are inherited from the source and are being audited before being treated as production-ready. File operations now refuse silent create/copy/move overwrites, require human approval before moving a target to Trash, recheck its fingerprint after approval, and protect undo from later user edits. The legacy file-controller desktop organizer routes through the preview-and-approval flow. Steam/Epic install/update and scheduler changes require human approval; MINDER no longer chooses Steam profiles, selects install drives or clicks Install automatically. Linux brightness fallback uses an argument-vector command rather than a shell. The built-in `send_message` action requires human approval of the exact recipient, platform and full message before it can send. The approval panel scrolls long messages instead of clipping them; messages too long to review in full are refused. Browser navigation accepts HTTP(S) addresses only (special schemes such as `file:`, `javascript:` and internal browser pages are blocked). High-impact browser controls, unknown action buttons, form submissions by Enter and closing browser tabs/sessions require HUD approval; the page, control and visible form values are rechecked before approved actions. Opaque desktop clicks/drags, field clearing/replacement, Enter/Delete and destructive shortcuts also require HUD approval. The Windows app launcher refuses dangerous URI schemes such as `file:`, `javascript:`, `data:`, `vbscript:`, `shell:`, `ms-msdt:` and `search-ms:`, while retaining supported app URIs. Replacing existing browser field contents requires review of previous and replacement values (passwords remain hidden); navigation away from edited forms or selected uploads asks first.
- Provider choice must be explicit. The default engine is the configurable **MY OWN SETUP** pipeline. Main conversation turns, coding jobs and one-shot helper requests use the selected LLM; they do not silently fall back to Gemini. Gemini Live is an optional mode.
- The desktop opens on Chat. The left rail is Inicio, Chat, Voz, Proveedores, Herramientas, Skills, Memoria, Historial, Ajustes and Diagnóstico. Inicio keeps the avatar, camera and video. The avatar's animation timer stops on the other sections. Chat, voice, providers, tools, skills, memory, history, settings and diagnostics are separate screens with solid backgrounds. Providers can be assigned there to conversation, coding or other tasks; the full engine panel still holds keys, the live model list and the connection test. Gemini is not required.
- Gemini Live and Gemini as a text model are different engines. The Google key is saved from **Proveedores**, labelled `Clave API de Google Gemini`. Saving the key does not switch engines and a long key is not treated as a connected session. Text typed before the session exists stays in a queue and is sent once when the session is actually open. The header shows `Iniciando`, `Conectando`, `Conectado`, `Reconectando` or `Error de conexión` separately from `Escuchando`, `Procesando` and `Hablando`.

## Windows installation

Use Python 3.11 or newer. Python 3.12 is a sensible starting point for this project.

Open PowerShell in the repository folder:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe setup.py
.\.venv\Scripts\python.exe main.py
```

The same steps are in `scripts/install_windows.ps1`. On Fedora, `scripts/install_fedora.sh` creates a virtual environment and runs `setup.py`. Neither script downloads a local model or builds an installer.

Before opening the assistant, you can run the read-only diagnostics command:

```powershell
.\.venv\Scripts\python.exe minder_doctor.py
```

It checks the Python/dependency environment, installed HUD asset, configured provider IDs,
visible default audio devices, and whether Playwright's Chromium and Firefox executables are
installed. The browser check does not launch a browser, download files, or contact a website.
The doctor never records audio, makes network requests, changes settings, or prints API-key values. A successful report is only a basic environment check;
it does not replace the real Windows acceptance checklist in `MINDER_SECURITY_REVIEW.md` or the focused [real voice acceptance procedure](MINDER_VOICE_ACCEPTANCE.md).

The setup script installs the dependencies listed in `requirements.txt` and attempts to install the Chromium and Firefox browsers used by browser automation. The browser download is non-fatal; it can be retried later with:

```powershell
.\.venv\Scripts\python.exe -m playwright install chromium firefox
```

Do not put API keys in source files or commits. Runtime configuration is stored locally in `config/api_keys.json`. When the operating system has a supported credential vault (Windows Credential Manager, macOS Keychain, or Linux Secret Service/KWallet), MINDER stores API secrets there and keeps only a reference in the config file. Without that vault, the file remains permission-restricted JSON, not encrypted storage. `python minder_doctor.py` reports which of the two is active and never prints secret values.

## Configure the assistant

On a fresh install, MINDER opens the first-run screen when the operating system has not been saved, and opens **ENGINE & PROVIDERS** when the pipeline has no LLM. Choose **MY OWN SETUP** to connect one. You can reopen that panel any time from the engine controls. The Google key, show/hide, save, test, change and delete controls stay in **Proveedores** afterwards. **Usar Gemini Live** opens the realtime session. **Usar Gemini como modelo de texto** assigns the OpenAI-compatible Gemini endpoint to the conversation. Neither choice happens just because a key was saved. The connection test calls Google's model list off the Qt thread; a successful list does not mean the voice session is open.

1. **LLM (required):** choose a supported direct provider, refresh its live model list, select a model, and save the connection. Most catalog entries use the OpenAI-compatible chat protocol; Anthropic is a separate native Messages API provider and uses a Claude Developer API key. The catalog includes local endpoints such as Ollama and LM Studio and hosted endpoints such as xKiro, Groq, OpenAI, DeepSeek, Mistral, xAI and OpenRouter. xKiro's model dropdown labels each option **FREE**, **PAID** or **PREMIUM** using the provider's live `access_tier` metadata; a model appearing in its public catalog does not by itself mean your account can call it. A compatible custom endpoint can also be entered.
2. **STT (for voice input):** choose Whisper. Its catalog includes local Whisper (requires the optional `faster-whisper` package and a model download) and hosted transcription options such as Groq Whisper and OpenAI Whisper.
3. **TTS (for spoken replies):** choose the computer's installed system voice, Piper (optional local neural voice), ElevenLabs or **xKiro Voice**. xKiro exposes a public voice catalogue that includes `mexican-female`; its speech API is billed per character and is not the same allowance as the free chat-model token quota. When xKiro is also your LLM provider, MINDER can reuse that saved xKiro key for TTS; an override key can be entered in the TTS panel. xKiro currently provides TTS but not speech-to-text, so use Whisper for microphone transcription.

For a Windows PC with 8 GB RAM, start with a hosted LLM rather than downloading a large language model locally. Local speech recognition can also use substantial memory; start with a small Whisper model if you install it.

### xKiro option

MINDER includes xKiro at `https://api.xkiro.com/v1`. xKiro advertises a no-card free tier with a daily token allowance (currently advertised as up to 500,000 tokens/day); this is a provider-side allowance, not a MINDER guarantee, and limits/eligibility can change. The dropdown reads the live model catalogue and marks free, paid and premium access tiers to make the distinction visible.

A model worth checking first is **Mistral Small 4** (`mistralai/mistral-small-2603`) when xKiro's live catalogue marks it FREE for your account. The provider's published catalogue describes it as a 256K-context model with tool use, vision and reasoning capabilities. Always use the current tier label in MINDER rather than relying on a model name or an old list.

### Privacy and fallback behavior

- A fresh configuration defaults to the provider pipeline.
- If the pipeline has no configured LLM or its required settings are invalid, MINDER stays idle and reports that provider setup is required.
- Main conversation and one-shot helper calls in provider mode stay on the selected LLM. A failed provider does not trigger a Gemini fallback or an implicit Gemini credential read.
- Coding jobs use the separately selected CODING provider when configured; otherwise they use the active pipeline LLM. The coding provider is called provider-only.
- In provider mode, MINDER's web-search action uses the DuckDuckGo path and does not contact Gemini for grounding. Gemini-grounded search is available only after the user explicitly selects Gemini Live.
- Gemini Live is used only after the user explicitly selects that engine and configures its credentials.
- The bundled wake-word model still recognises **“Hey Jarvis”**. Keep wake-word detection disabled until a genuine MINDER wake-word model is available. There is no `hey_minder.onnx` in this repository, and no wake-word training has been run.
- **Automatic interruption** (Controls → INTERRUPT) is off by default. When enabled, MINDER can stop speaking if the echo guard hears a different sustained voice. That depends on the room and speakers. It is not a certified microphone test. Push-to-talk and the stop control still work with it off.

### Third-party plugins

Only the template is shipped. Plugins discovered in `plugins/` remain OFF until you explicitly enable them in **PLUGIN MANAGER**. MINDER reads the literal `PLUGIN` metadata without importing the module; enabling it saves the SHA-256 of that exact source. If you replace or edit the file, the new hash is not approved and the plugin remains OFF until you review and enable that version. Read plugin source before enabling it: once enabled and invoked, plugin code runs with the same Windows user permissions as MINDER.

## Tests and verification

The GitHub Actions workflow checks Python syntax on Python 3.11, 3.12 and 3.13, runs the standard-library regression suite, and runs the Qt-offscreen provider regression suite. Provider settings TEST and model/voice catalogue refresh execute on worker threads; their results return through Qt signals, and generation/fingerprint checks discard stale responses. Automatic discovery and manual refresh share one per-provider request gate, so the two paths cannot race to overwrite a combo box. Catalogue fingerprints exclude the currently selected model/voice (a selection from the catalogue should not trigger another fetch) and use SHA-256 so credential values do not appear in worker tags. Concurrent requests for the same local speech model share one provider build, while APPLY invalidates pending work without waiting for model loading. Its Windows Server 2025 job installs Playwright's Chromium and Firefox runtimes and launches each headlessly against a local-only HTML/JavaScript smoke page before running the full Windows regression suite. It constructs the MINDER Qt main window in offscreen mode, checks the HUD, queued state update, transcript surface, four translucent frame panels, non-overlapping minimum/default layouts and nine floating overlays; the latest workflow also repeats the layout smoke test at 125% and 150% Qt display scaling. The overlay smoke test uses empty fixtures for audio endpoints and memory, so it does not open devices or read personal memory. The safety tests cover human approvals and concurrency, browser URL restrictions and unsaved forms, risky desktop input, desktop file organization, file deletion and Trash approval, Steam/Epic update and scheduler approval, Linux brightness command construction, DevAgent project paths and command execution, code-helper file access and execution, file-processor outputs, Python execution and archive extraction. These tests use mocks for operating-system actions; they do not prove that the target Windows desktop, browser, microphone or speakers work. The suite also verifies that provider-pipeline one-shot requests, coding calls and visual screen lookup do not silently fall back to Gemini. The provider regression exercises a synthetic voice turn from microphone PCM through VAD → STT → LLM → TTS and checks the spoken response; a separate PTT scenario confirms that audio stays buffered until release and is transcribed only after the release boundary. The main-app PTT queue serializes accepted mic frames with the release marker, rejects late frames after release, and reports bounded-queue backpressure without crashing the event loop. These are synthetic/local checks, not a microphone or speaker hardware test. Audio-device regression tests cover cache invalidation, callback-based microphone transport, clock-paced speaker transport, and failed-probe caching; they use mocks and do not test physical audio hardware. Memory persistence tests verify atomic file replacement, preservation of the last good JSON file when replacement fails, and concurrency safety between remembered facts and session summaries. Plugin discovery inspects literal metadata without executing modules, defaults third-party plugins to OFF, and pins explicit activation to the approved SHA-256 source. Reminder and report outputs are created with unique names rather than overwriting an earlier same-time file.

After installing the application dependencies, the provider package also has a local regression suite:

```powershell
.\.venv\Scripts\python.exe -m providers._tests
```

That suite exercises the provider pipeline with mocks and a local test server. It does not replace a real test on Windows with your microphone, speakers, browser and installed applications.

## Project notes

- [Canonical MINDER product charter and definition of done](MINDER_PRODUCT_CHARTER.md)
- [MINDER project plan](MINDER_PROJECT_PLAN.md)
- [Hey MINDER wake-word training and acceptance guide](MINDER_WAKE_WORD_TRAINING.md)
- [Hey MINDER Windows training compatibility audit](MINDER_WAKE_WORD_WINDOWS_COMPATIBILITY.md)
- [Upstream source](https://github.com/FatihMakes/Mark-LVI)
- [CC BY-NC 4.0 license](https://creativecommons.org/licenses/by-nc/4.0/)

Before calling a feature complete, verify it on the target Windows machine. Never claim an action succeeded unless its result was actually observed, and require confirmation for destructive or irreversible operations.



## Direct model providers

MINDER's **MODEL & PROVIDERS** offers direct local OpenAI-compatible servers, hosted OpenAI-compatible APIs, and the native Anthropic Messages API adapter. Choose the provider, enter its own API key when required, then refresh the model list. MINDER calls the selected provider directly; Free Claude Code is not a MINDER provider or runtime dependency.

See [the direct provider catalogue and compatibility notes](PROVIDER_CATALOG.md). It includes 55 OpenAI-compatible services and local endpoints, plus the separate native Anthropic adapter. Other OAuth and non-OpenAI-protocol services remain unavailable until their dedicated flows are implemented and tested.

**Authentication status:** OpenAI-compatible services use their own API keys or local endpoint configuration. Google AI Studio (Gemini) is one of those optional OpenAI-compatible endpoints and is not required; Gemini Live is still a separate explicit choice. Anthropic uses a Claude Developer API key from the Anthropic Console and the native Messages API; API billing is separate from Claude.ai Pro/Max subscriptions. MINDER does not support Claude.ai subscription OAuth or session-token reuse. OpenAI/ChatGPT subscription OAuth and GitHub Copilot OAuth are not yet implemented. Vertex AI ADC, Amazon Bedrock signing, Azure deployment configuration and Cloudflare account-scoped routing also remain pending.
