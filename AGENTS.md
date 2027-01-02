# AGENTS.md

- Setup: `uv sync --locked`
- Lint: `uv run ruff check` and `uv run ruff format --check`
- Test: `uv run pytest` (no network; GitHub is faked)
- Try a skill change: `uv run gitdig setup`, then `/gitdig …` in Claude Code or `$gitdig …` in Codex. The tests do not cover `src/gitdig/skill/SKILL.md`.

## Do not change

- **The program checks quotes and decides, not the session.** A quote must be found in the file at that revision, and the program computes the line numbers. Otherwise the claim becomes unknown with no link. A verdict must never point at text the source does not contain.
- **Private repositories are refused**: `is:public` on every search, the filter on results, and the check before a read. Whatever a token allows, private code must not reach a model.
- **gitdig calls no hosted model and reads no AI tool's credentials.** The person's own session does the thinking on their plan. Only `gitdig ask` calls a model, through Ollama on the same computer: it refuses any other address and any model Ollama forwards to its cloud. Anthropic does not permit third-party apps to offer Claude sign-in: https://code.claude.com/docs/en/legal-and-compliance. A ChatGPT sign-in is on hold on the branch `chatgpt-sign-in`; it never got an answer from a real account.
- **One call prints at most 25,000 characters** and says what it left out. Agent tools cut longer output without the session noticing.
