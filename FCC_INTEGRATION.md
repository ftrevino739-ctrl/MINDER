# Free Claude Code integration

MINDER connects to Free Claude Code (FCC) as a separate local service. It does not vendor FCC source code or duplicate its OAuth implementation.

## Why this is a bridge

FCC's current project documents a local OpenAI-compatible API, a catalogue of 61 providers, and OAuth flows for OpenAI / ChatGPT and GitHub Copilot. It also supports API-key providers and local model servers such as Ollama, LM Studio and llama.cpp. Keeping FCC as a separate process preserves its own updater, provider integrations, OAuth browser flow and license boundary.

FCC is licensed separately under AGPL-3.0. MINDER remains an independent client and does not copy FCC modules into this repository.

## Install and connect

1. Install FCC using its official instructions: https://github.com/Alishahryar1/free-claude-code
2. Start FCC and open its Admin UI at http://127.0.0.1:8082.
3. In FCC Admin, connect the providers you actually have access to:
   - OpenAI / ChatGPT: OAuth sign-in through the browser.
   - GitHub Copilot: install the Copilot CLI version required by FCC, then connect GitHub Copilot in OAuth providers.
   - Other cloud providers: configure their API keys in FCC Providers.
   - Local providers: start Ollama, LM Studio or llama.cpp and configure the local endpoint in FCC.
4. In FCC Model Config, select a default model. Configure fallback models only if you explicitly want FCC to route around provider failures.
5. In MINDER, open MODEL & PROVIDERS, choose MY OWN SETUP, select Free Claude Code as the LLM provider and press REFRESH to load FCC's model list.
6. Select the model ID returned by FCC, then SAVE & APPLY.

MINDER talks to the local OpenAI-compatible endpoint at `http://127.0.0.1:8082/v1`. The local FCC service must be running while MINDER uses it. If FCC proxy authentication is enabled, paste its local proxy token into MINDER's API key field; otherwise leave the key empty.

## What is and is not delegated

- FCC owns provider OAuth, API credentials, provider model catalogue, retry policy and any configured fallback routing.
- MINDER owns the desktop assistant, voice pipeline, tools, memory, confirmations and local computer actions.
- MINDER does not silently change to FCC or another vendor. FCC is used only when Free Claude Code is explicitly selected as MINDER's LLM provider.
- FCC's provider-side fallback configuration is independent. Review it in FCC Admin if you require a single fixed upstream model.
- Codex, Claude Code and the other FCC harnesses are separate coding-agent integrations. Selecting FCC as MINDER's LLM does not silently install those harnesses or grant subscriptions.

## Troubleshooting

- If the model list is empty, make sure FCC is running, check its Admin UI, and press REFRESH again.
- If FCC returns 401/403, check whether Proxy Authentication is enabled and whether MINDER has the matching token.
- If FCC returns 404, choose a model ID shown by FCC's Model Config / model picker.
- Do not expose FCC's local port to the public internet. Keep the proxy bound to loopback unless you have separately configured authentication and network controls.
