# Provider integration status

MINDER connects directly to providers. Free Claude Code is a reference for its provider catalogue and authentication distinctions, not a runtime dependency and not a selectable MINDER provider.

## Direct providers available now

The OpenAI-compatible LLM adapter supports direct model discovery and chat-completions requests for providers that expose that protocol. Configure each provider's own API key in MINDER. The current direct catalogue includes:

- Local/self-hosted: Ollama, LM Studio, llama.cpp, vLLM, Jan.
- API and model gateways: OpenAI API, OpenRouter, Groq, xAI, DeepSeek, Mistral, Mistral Codestral, NVIDIA NIM, ClinePass, Alibaba Cloud, QwenCloud Token Plan, QwenCloud Coding Plan, Together AI, DeepInfra, SiliconFlow, Nebius Token Factory, Chutes, Featherless AI, Agnes AI, ZenMux, W&B Inference, OpenCode Zen, OpenCode Go, Vercel AI Gateway, Hugging Face Inference, Cohere, Wafer, Kimi API, Kimi Code, Kilo.ai, MiniMax, Cerebras, SambaNova, Fireworks AI, Novita AI, Z.ai Coding Plan, Z.ai API, TokenRouter, NaraRoute, Poolside AI, LLM7.io, Scaleway, Lightning AI, Experiential Labs, Cheaper Inference, OrcaRouter, Atlas Cloud, xKiro, Opper and Ollama Cloud.

The provider picker also displays these FCC-catalogue services as disabled until their dedicated connection adapter is complete: OpenAI / ChatGPT OAuth, GitHub Copilot OAuth, Anthropic, Azure OpenAI, Google AI Studio (Gemini), Google Vertex AI, Amazon Bedrock and Cloudflare Workers AI. They are intentionally not selectable yet; MINDER does not pretend a generic API key is OAuth or that an OpenAI-compatible adapter can speak every vendor protocol.

Not every upstream model exposes identical tool-calling, vision, streaming or reasoning behavior. A successful model-list request does not guarantee that every model supports every MINDER capability. Provider limits, billing and free tiers are controlled by the upstream service.

## Authentication and protocol work remaining

- OpenAI / ChatGPT subscription OAuth: native browser/device OAuth, secure token storage, refresh and Codex endpoint adapter are pending.
- GitHub Copilot OAuth: native GitHub device flow, Copilot token lifecycle and compatible request adapter are pending.
- Anthropic native Messages API: dedicated Anthropic adapter pending.
- Google Vertex AI Application Default Credentials: ADC flow pending.
- Amazon Bedrock: AWS bearer/signing and region configuration pending.
- Azure OpenAI: deployment-specific endpoint and API version configuration pending.
- Cloudflare Workers AI: account ID and account-scoped endpoint composition pending.
- Google AI Studio Gemini: Gemini OpenAI-compatibility endpoint and key handling need dedicated live validation.

MINDER will not claim a provider is connected until its real authentication and request path is implemented and tested.

## FCC as a reference

The provider names and authentication distinctions are based on the upstream [Free Claude Code provider catalog](https://github.com/Alishahryar1/free-claude-code/blob/main/README.md) and its [provider metadata](https://github.com/Alishahryar1/free-claude-code/blob/main/src/free_claude_code/config/provider_catalog.py). MINDER does not embed FCC, proxy through FCC, or require FCC to run.
