# Provider integration status

MINDER connects directly to providers. Free Claude Code is a reference for its provider catalogue and authentication distinctions, not a runtime dependency and not a selectable MINDER provider.

## Direct providers available now

The OpenAI-compatible LLM adapter supports direct model discovery and chat-completions requests for providers that expose that protocol. Configure each provider's own API key in MINDER. Anthropic is supported separately through MINDER's native Messages API adapter; it is not routed through the OpenAI-compatible transport. The current OpenAI-compatible catalogue includes:

- Local/self-hosted: Ollama, LM Studio, llama.cpp, vLLM, Jan.
- API and model gateways: OpenAI API, OpenRouter, Groq, xAI, DeepSeek, Mistral, Mistral Codestral, NVIDIA NIM, ClinePass, Alibaba Cloud, QwenCloud Token Plan, QwenCloud Coding Plan, Together AI, DeepInfra, SiliconFlow, Nebius Token Factory, Chutes, Featherless AI, Agnes AI, ZenMux, W&B Inference, OpenCode Zen, OpenCode Go, Vercel AI Gateway, Hugging Face Inference, Cohere, Wafer, Kimi API, Kimi Code, Kilo.ai, MiniMax, Cerebras, SambaNova, Fireworks AI, Novita AI, Z.ai Coding Plan, Z.ai API, TokenRouter, NaraRoute, Poolside AI, LLM7.io, Scaleway, Lightning AI, Experiential Labs, Cheaper Inference, OrcaRouter, Atlas Cloud, xKiro, Opper and Ollama Cloud.

The provider picker keeps these services disabled until their own adapters exist: OpenAI / ChatGPT OAuth, GitHub Copilot OAuth, Azure OpenAI, Google Vertex AI, Amazon Bedrock and Cloudflare Workers AI. Google AI Studio's Gemini API is selectable through the documented OpenAI-compatible endpoint `https://generativelanguage.googleapis.com/v1beta/openai/`. That path is optional, uses the user's own API key, and is not Gemini Live. A successful model-list request still does not prove that every model supports tools, vision or streaming. MINDER does not pretend a generic API key is OAuth.

Not every upstream model exposes identical tool-calling, vision, streaming or reasoning behavior. A successful model-list request does not guarantee that every model supports every MINDER capability. Provider limits, billing and free tiers are controlled by the upstream service.

## Native protocol provider available now

- **Anthropic Messages API:** native `POST /v1/messages` and `GET /v1/models` adapter with direct Developer API key authentication, native tool-use/tool-result conversion, image input and SSE streaming. Configure a Claude API key from the Anthropic Console in MINDER's provider panel. API usage is billed under Anthropic's API account and is separate from a Claude.ai Pro/Max subscription. MINDER does not claim Claude.ai subscription OAuth, does not reuse browser sessions, and does not connect through Free Claude Code. Model discovery and request formatting are covered by mocked tests; a real key, workspace-specific access and live billing have not been verified in this repository's CI.

## Authentication and protocol work remaining

- OpenAI / ChatGPT subscription OAuth: native browser/device OAuth, secure token storage, refresh and Codex endpoint adapter are pending.
- GitHub Copilot OAuth: native GitHub device flow, Copilot token lifecycle and compatible request adapter are pending.
- Google Vertex AI Application Default Credentials: ADC flow pending.
- Amazon Bedrock: AWS bearer/signing and region configuration pending.
- Azure OpenAI: deployment-specific endpoint and API version configuration pending.
- Cloudflare Workers AI: account ID and account-scoped endpoint composition pending.
- Google AI Studio Gemini: the OpenAI-compatible endpoint is wired and covered by the catalog test. A real key, quota and live model list have not been exercised in CI. Gemini Live remains a separate, explicit engine and is not required.

MINDER will not claim a provider is connected until its real authentication and request path is implemented and tested.

## FCC as a reference

The provider names and authentication distinctions are based on the upstream [Free Claude Code provider catalog](https://github.com/Alishahryar1/free-claude-code/blob/main/README.md) and its [provider metadata](https://github.com/Alishahryar1/free-claude-code/blob/main/src/free_claude_code/config/provider_catalog.py). MINDER does not embed FCC, proxy through FCC, or require FCC to run.
