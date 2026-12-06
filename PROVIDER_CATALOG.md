# Provider integration status

MINDER connects directly to providers. Free Claude Code is a reference for its provider catalogue and authentication distinctions, not a runtime dependency and not a selectable MINDER provider.

## Supported now

The OpenAI-compatible LLM adapter supports direct model discovery and chat-completions requests for providers that expose that protocol. Configure the provider's own API key in MINDER. The currently catalogued providers are:

- Local/self-hosted: Ollama, LM Studio, llama.cpp, vLLM, Jan.
- API and model gateways: OpenAI API, OpenRouter, Groq, xAI, DeepSeek, Mistral, Mistral Codestral, NVIDIA NIM, ClinePass, Alibaba Cloud, QwenCloud Token Plan, QwenCloud Coding Plan, Together AI, DeepInfra, SiliconFlow, Nebius Token Factory, Chutes, Featherless AI, Agnes AI, ZenMux, W&B Inference, OpenCode Zen, OpenCode Go, Vercel AI Gateway, Hugging Face Inference, Cohere, Wafer, Kimi API, Kimi Code, Kilo.ai, MiniMax, Cerebras, SambaNova, Fireworks AI, Novita AI, Z.ai Coding Plan, Z.ai API, TokenRouter, NaraRoute, Poolside AI, LLM7.io, Scaleway, Lightning AI, Experiential Labs, Cheaper Inference, OrcaRouter, Atlas Cloud, xKiro, Opper and Ollama Cloud.

Not every upstream model exposes identical tool-calling, vision, streaming or reasoning behavior. A successful model-list request does not guarantee that every model supports every MINDER capability. Provider limits, billing and free tiers are controlled by the upstream service.

## Authentication and adapters not yet implemented

The upstream FCC catalog distinguishes connected-account OAuth from API-key configuration. MINDER must preserve that distinction:

- OpenAI / ChatGPT subscription OAuth: not yet implemented as a native MINDER connection.
- GitHub Copilot OAuth: not yet implemented as a native MINDER connection. A GitHub PAT or Copilot subscription cannot be treated as an arbitrary OpenAI API key.
- Anthropic native Messages API: requires a dedicated Anthropic adapter; not yet supported by the OpenAI-compatible adapter.
- Google Vertex AI Application Default Credentials: dedicated ADC flow not yet implemented.
- Amazon Bedrock: AWS bearer/signing and region configuration need a dedicated adapter.
- Azure OpenAI: deployment-specific endpoint and API version configuration need a dedicated adapter.
- Cloudflare Workers AI: account ID and account-scoped endpoint composition need a dedicated adapter.
- Google AI Studio's Gemini OpenAI-compatibility layer requires its documented endpoint and key handling; validate against live credentials before marking it supported.

These are intentionally documented as pending rather than shown as working OAuth buttons. MINDER will not claim a provider is connected until its real authentication and request path are implemented and tested.

## FCC as a reference

The provider names and authentication distinctions are based on the upstream [Free Claude Code provider catalog](https://github.com/Alishahryar1/free-claude-code/blob/main/README.md) and its [provider metadata](https://github.com/Alishahryar1/free-claude-code/blob/main/src/free_claude_code/config/provider_catalog.py). MINDER does not embed FCC, proxy through FCC, or require FCC to run.
