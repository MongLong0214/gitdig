# gitdig

**Discover open source you didn’t know to search for.**

Ask a question that stars can’t answer:

> Can I get timestamped captions while someone is still talking?

**The catch is one flag.** In the `whisper.cpp` microphone example, the default mode updates a line as you speak but leaves out timestamps. Switch to `--step 0` and you get timestamps, but the example waits for a pause. Neither mode gives you both out of the box.

[Read the switch in the source](https://github.com/ggml-org/whisper.cpp/blob/c331e9ca30b539cb5104150cabd654b6d6cd011c/examples/stream/stream.cpp#L132-L142) · [Compare the two outputs](https://github.com/ggml-org/whisper.cpp/blob/c331e9ca30b539cb5104150cabd654b6d6cd011c/examples/stream/README.md#output-format)

*Hand-checked example, not a live result. Gitdig is in development.*

## Try it

gitdig works inside the Codex or Claude Code session you already have. With [uv](https://docs.astral.sh/uv/) installed:

```sh
uv tool install git+https://github.com/MongLong0214/gitdig
gitdig setup
```

Then ask, in any language:

- Claude Code: `/gitdig just the vocals out of a song, on my Mac, no uploads, no terminal`
- Codex: `$gitdig just the vocals out of a song, on my Mac, no uploads, no terminal`

You get one verdict: what fits, its biggest catch, how to start, and links to the source lines gitdig checked. It flags what it couldn’t verify and doesn’t run the recommended apps. Then change your mind in the same conversation: “it also has to be free for commercial use”.

**Nothing particular in mind?** Type just `/gitdig` or `$gitdig` and pick a field such as Audio & Music, or name any topic of your own. You get up to five different things you can do, with one project for each. Pick one to compare alternatives.

**Wondering about a tool you already use?** Paste its GitHub link, with a reason if you have one: `/gitdig https://github.com/openai/whisper same job, easier to install`. You get what you would gain, what you would lose and what blocks the move, or a plain “keep it”.

**Who does what.** Your session thinks, on the plan you already pay for. gitdig searches GitHub, reads the source at a fixed revision and prints a link only after finding the quoted text in that file. It calls no model and reads no credentials of either tool.

- `gitdig setup` writes one skill file for each tool you have: `~/.claude/skills/gitdig` and `~/.agents/skills/gitdig`. Delete those folders and run `uv tool uninstall gitdig` to remove it.
- Codex may ask for network access, because its sandbox blocks it by default.
- If you reach GitHub’s limit for signed-out use, start your session with `GITHUB_TOKEN=$(gh auth token)` set.
- From a clone: `uv sync`, then `uv run gitdig --help`. Tests: `uv run pytest`.

Not built yet: saving, following and running on a local model without Codex or Claude Code.

## What we’re building

- **Make a choice.** See which requirements your machine meets.
- **Follow a question.** Save a project for later, or follow the problem to find out when a release changes the answer.

Today, gitdig runs inside Codex or Claude Code. Standalone local model support is planned. [See the product plan](docs/PRD.md).

## License

[MIT](LICENSE)
