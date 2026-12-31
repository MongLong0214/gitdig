# AGENTS.md

- Setup: `uv sync --locked`
- Lint: `uv run ruff check`
- Test: `uv run pytest` (no network; GitHub and OpenAI are faked)

## Do not change

- **Quotes are verified by the program before a link is printed.** The model's quote must be found in the fetched file at that revision, and the program computes the line numbers. Otherwise the claim becomes unknown with no link. A verdict must never point at text the source does not contain.
- **`is:public` on every search, plus the filter that drops `private: true` results.** Private code must never reach the model, whatever the query or token allows.
- **No API-key billing fallback.** Inference runs only on the person's ChatGPT plan. Never read `OPENAI_API_KEY` or switch billing paths when the plan fails.
- **Sign-in with a Claude plan is not offered.** Anthropic does not permit third-party apps to offer it: https://code.claude.com/docs/en/legal-and-compliance
