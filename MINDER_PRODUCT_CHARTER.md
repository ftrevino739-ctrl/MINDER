# MINDER — Product charter and source of truth

**This document is the canonical product definition.** Read it before changing architecture, scope, defaults, user-facing behavior, or roadmap. If an implementation shortcut or inherited Mark LVI behavior conflicts with this charter, preserve the MINDER product intent and adapt the implementation safely. Update this document when the user explicitly changes a product decision.

## 1. The product in one sentence

**MINDER is a personal, Jarvis-style desktop assistant that can listen, converse and reason, remember useful context, and safely operate the user's computer on their behalf.**

It is a complete desktop assistant, not merely a chatbot with a microphone, a wake-word detector, a browser, an operating system, a dashboard, or a collection of unrelated automation scripts.

The central loop is:

**Perceive → understand and plan → respond → act with the right authority → observe the result → remember what matters.**

Voice is a natural primary interface, while text remains a fully supported first-class interface.

## 2. Product pillars

1. **Conversation and reasoning**
   - Natural multi-turn conversation, follow-up context, clarification when genuinely necessary, and multi-step task planning.
   - Report what was actually observed. Never claim an action succeeded just because a command was issued.
   - Respond in the language of the user's latest message where supported.

2. **Voice as a complete input/output path**
   - Configurable speech-to-text (STT), language model (LLM), and text-to-speech (TTS): STT → LLM/tools → TTS.
   - Push-to-talk and text input must remain usable even if wake-word detection is absent or disabled.
   - Device selection, visible listening/speaking state, interruption, bounded audio buffers, and graceful recovery are core reliability requirements.
   - Automatic barge-in and a genuine “Hey MINDER” detector are enhancements, not prerequisites for the core assistant.

3. **Useful computer agency**
   - Open and operate supported desktop applications; interact with supported browser workflows; search the web; inspect and manage files; assist with coding and projects; provide system, reminder, media and other useful tools.
   - Tool availability must be discovered and represented honestly. Unsupported actions must not be simulated in prose.
   - Long-running work should show status and return a result without freezing the UI.

4. **Persistent, user-controlled memory**
   - Remember useful facts, preferences, project state, decisions, and unresolved next steps across sessions.
   - Memory must be inspectable and controllable by the user, including the ability to correct or forget information.
   - Session summaries must not be consumed until successfully generated and durably saved; failed writes must preserve source turns.
   - Never commit a user's memory database, credentials, recordings, or private data.

5. **Safety, consent and reversibility**
   - Ask for human approval before destructive, irreversible, sensitive, external, or consequential actions.
   - Show the exact target and meaningful details before approval (for example, recipient and full message text).
   - Recheck state after approval to prevent stale approvals from acting on changed targets.
   - Prefer Trash, previews, unique output paths and guarded undo over silent destructive operations.
   - A model saying it has permission is not permission. If the approval UI is unavailable, fail closed.

6. **A polished desktop identity**
   - Native-feeling Windows desktop app with a restrained, premium Liquid Glass-inspired HUD.
   - Clear status, transcript, controls, provider settings, memory and confirmation surfaces.
   - Avoid neon-heavy or generic “AI demo” styling. Product identity is MINDER; inherited Jarvis names may remain internally for compatibility only.

## 3. Provider, privacy and cost rules

- The user chooses the LLM, STT and TTS providers independently where supported.
- Provider selection is explicit and visible. A timeout, quota error, missing key or malformed response must never silently switch to Gemini or another vendor.
- Audio, screen captures and other sensitive inputs must only go to the provider selected for that function. Do not route them elsewhere as a fallback.
- Hosted inference is the default practical strategy for the main LLM on the target hardware. Local endpoints and local speech models may be offered as optional choices.
- Do not require a large local LLM, dedicated NVIDIA GPU, or expensive hardware.
- Never promise a provider's free quota, no-card status, model quality, tool support or price as permanent. Verify current provider metadata and distinguish free, paid and premium access.
- Never hard-code credentials or commit API keys. Keep runtime secrets local and out of logs.
- A provider error should be explained with a useful, actionable status while preserving the user's chosen configuration.

## 4. Target environment and engineering constraints

Primary acceptance target: **Windows 11 on the user's 8 GB RAM PC** (Ryzen 5-class 4-core/8-thread CPU, integrated Radeon graphics, no NVIDIA GPU).

- Keep idle memory, startup cost, audio buffering and background work bounded.
- Avoid requiring CUDA, an NVIDIA GPU, or heavyweight local models.
- Keep network calls, provider probes, catalog requests, model loads, synthesis and other slow work off the Qt main thread.
- Maintain strict thread ownership: Qt widgets only on the Qt thread; tools run on workers; one QApplication.
- Preserve a text-only path when audio devices or speech providers are unavailable.
- Windows is first. macOS/Linux compatibility may remain, but must not be claimed as physically validated without testing those platforms.
- Prefer small, reviewable commits with focused regression tests and a full CI run.

## 5. What MINDER is not

- Not LumenOS, Drift OS, Linden Browser, FROST, or a replacement operating system.
- Not a web browser or remote dashboard as its primary product.
- Not a chatbot that only answers questions and cannot use tools.
- Not a wake-word-only application. Wake word is optional activation for the full assistant.
- Not an autonomous agent with unrestricted permission to delete, send, purchase, install, shut down or alter the user's system.
- Not a product that silently changes model vendors, uploads microphone/screen data to an unselected provider, or fabricates completion.

## 6. Current implementation reality (2026-12-08 UTC)

Implemented foundations include the Windows-first Qt desktop application, provider pipeline and live catalog plumbing, STT/TTS adapters, synthetic VAD/PTT voice-turn regression, FIFO serialization for overlapping typed and recognized-speech requests, bounded text-only reconnect context, hosted Whisper language metadata mapping into Piper voice selection, strict tool-response correlation, sequential tool batches that stop safely after unexpected execution exceptions, explicit interruption handling, desktop/browser/file/code tools, confirmation/undo safeguards, a confirmation lane reserved while an approved irreversible operation executes, plugin hash approvals, persistent memory, session summarization, Liquid Glass UI surfaces, read-only environment diagnostics, runtime microphone callback-warning feedback, and CI coverage.

The last fully verified baseline is GitHub Actions run **#688**, code commit `28cf04283446e380ac2634530c4cff7918eff3db`. All five jobs passed: Python 3.11, 3.12, 3.13, Windows regression and provider regression. Each Python matrix job passed 466 unit/safety tests; Windows passed 466 tests (two platform/environment skips), Chromium/Firefox offline checks, environment doctor, app import, Qt window construction and 125%/150% scaling checks; provider regression passed 158 checks with zero failures.

The latest hardening adds two protections. A failed tool execution is reported as unverified, all later calls in that batch are marked not executed, and genuine cancellation is not converted into a normal tool error. Separately, a second irreversible confirmation cannot be opened while an already approved operation is still running; the confirmation lane is released when its completion/result callback returns.

Microphone callback diagnostics are now part of the runtime path. Distinct PortAudio warnings, including input overflow with dropped samples, are reported once per stream in the activity log; repeated flags are deduplicated and logger failures cannot interrupt the audio callback. GitHub Actions run **#702** validated code commit `2b0d33f591b89003728d3709f3a1ec9062768f01`: **all 5 jobs passed**. Python 3.11, 3.12 and 3.13 each passed **475 tests**; Windows passed **475 tests (two platform/environment skips)** plus browser, doctor, Qt and 125%/150% layout checks; provider regression passed **158 checks with zero failures**.

GitHub Actions run **#698** validated code commit `53fe6f592a2aee452f225444db889d790e9a230b` successfully: **all 5 jobs passed**. Python 3.11, 3.12 and 3.13 each passed **469 tests**; Windows passed **469 tests (two platform/environment skips)** plus Chromium/Firefox offline checks, source compilation, environment doctor, app import, Qt window construction and 125%/150% layout checks; provider regression passed **158 checks with zero failures**.

A green CI run is not physical acceptance. The following remain open and must not be described as complete:

- Real Windows 11 installation, first launch, restart, packaging and clean-machine acceptance.
- Actual microphone, speaker, device switching, Spanish transcription, chosen voice, end-to-end latency and long-session stability.
- Real provider/model/voice selection based on current cost, availability, tool calling, vision and measured latency.
- Real desktop/browser/file workflows on the user's machine, including native dialogs and approval/undo behavior.
- Automatic voice barge-in; current interruption is explicit user-triggered cancellation.
- A genuine custom `Hey MINDER` ONNX model. The inherited “Hey Jarvis” model must remain disabled; no wake-word datasets or personal recordings have been downloaded and no training has started.
- Final UI polish and display review on the target PC.

## 7. Definition of done

MINDER is not “100% complete” or production-ready until all of the following are true:

1. CI is green on supported Python versions and Windows regression.
2. The app installs, launches, closes and relaunches on the target Windows 11 PC without losing configuration or memory.
3. The selected provider completes real text conversations, tool calls and error recovery without silent vendor fallback.
4. Real microphone → STT → LLM/tools → TTS works in the user's language with acceptable latency; PTT and text remain reliable.
5. Interruption stops generation/speech cleanly; already-dispatched external actions remain governed by their own approval gate.
6. User-approved desktop, browser, file and coding workflows work against disposable test data; cancel, stale approval and undo paths are verified.
7. Memory can be inspected, updated and forgotten; session summaries survive failed generation or persistence.
8. The HUD is legible and usable at normal Windows display scaling and the user's actual screen size.
9. Secrets and private memory/recordings are excluded from source control and logs.
10. Known limitations, license obligations, installation, recovery and release steps are documented.

## 8. Roadmap and phase gates

| Phase | Scope | Status |
|---|---|---|
| 1. Product foundation | MINDER identity, inherited-source attribution, Windows-first architecture, CI | Implemented; CI green |
| 2. Provider architecture | Explicit LLM/STT/TTS selection, catalog, no silent fallback, errors/retries | Foundation implemented; live provider choice and hardware measurement pending |
| 3. Conversation and memory | Multi-turn context, long-session summaries, persistent user-controlled memory | Explicit opt-in saves, inspect/update/forget tool path and validation implemented; real user workflow acceptance pending |
| 4. Voice | PTT/VAD, STT→LLM→TTS, device handling, explicit interrupt | Synthetic regression green; physical audio and latency acceptance pending |
| 5. Computer agency | Desktop/browser/files/code/reminders/system tools, approvals and undo | Automated safety coverage; target-PC workflow acceptance pending |
| 6. Interface | Liquid Glass HUD, provider, memory, audio and confirmation surfaces | Qt construction and scaling smoke tests green; visual/hardware polish pending |
| 7. Wake word | Local optional “Hey MINDER” model | Supporting safe training pipeline only; no dataset/model/training yet; disabled |
| 8. Release | Windows packaging, clean install, upgrade/uninstall, final acceptance | Not started / blocked on target-PC acceptance |

## 9. Source, license and provenance

MINDER is an independent adaptation of Mark LVI by FatihMakes, not a clean-room implementation. Preserve attribution and the repository's **CC BY-NC 4.0** terms. The current license does not permit commercial use. Do not remove or relicense inherited material without first resolving the applicable rights.

## 10. Rules for future work

Before every substantial change, ask: **Does this make MINDER better at listening, understanding, remembering, safely acting on, or reporting work on the user's computer?** If not, it is not core scope.

Do not optimize for a green mock test by weakening real safety. Do not replace missing functionality with claims. Do not start wake-word training or download large datasets as a substitute for completing the core assistant. Keep the central product definition intact.


### Memory consent and controls (feature branch)

- Long-term fact storage is opt-in: MINDER must not persist a personal detail merely because it appeared in conversation. The save tool description and core prompt require an explicit user instruction such as “remember this” / “guarda esto”.
- Users can inspect stored facts by asking what MINDER remembers (local recall lookup), correct a fact by saving the replacement to the same category/key, and forget a specific fact through the new `forget_memory` tool.
- The local `recall_memory` lookup also searches the small rolling session-summary window (kept separate from persistent facts), so prior project decisions and unresolved next steps can be recovered on demand without copying full transcripts into long-term memory.
- Memory writes validate category, key and non-empty value. Forgetting is restricted to the six user-facing fact categories and cannot target internal session summaries.
- The prompt prohibits storing credentials, financial account details, sensitive personal data, private transcripts and microphone recordings. This is a model/tool policy guard, not a substitute for a formal data-loss-prevention classifier.
- Regression tests cover opt-in language, key/category validation, update-in-place, scoped forgetting and preservation of session summaries.
