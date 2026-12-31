# gitdig

**Discover open source you didn’t know to search for.**

Pick **Audio & Music** without typing a word. Or ask a question that stars can’t answer:

> Can I get timestamped captions while someone is still talking?

**The catch is one flag.** In the `whisper.cpp` microphone example, the default mode updates a line as you speak but leaves out timestamps. Switch to `--step 0` and you get timestamps, but the example waits for a pause. Neither mode gives you both out of the box.

[Read the switch in the source](https://github.com/ggml-org/whisper.cpp/blob/c331e9ca30b539cb5104150cabd654b6d6cd011c/examples/stream/stream.cpp#L132-L142) · [Compare the two outputs](https://github.com/ggml-org/whisper.cpp/blob/c331e9ca30b539cb5104150cabd654b6d6cd011c/examples/stream/README.md#output-format)

*Hand-checked example, not a live result. Gitdig is in development.*

## What we’re building

- **Explore a field.** Find different things you can do, not five variations of the same tool. Any topic works as a starting point, even if it isn’t listed.
- **Make a choice.** Paste a GitHub link to find alternatives. See what you gain, what you lose and which requirements your machine meets.
- **Follow a question.** Save a project for later, or follow the problem to find out when a release changes the answer.

Discovery requires a supported AI subscription (default) or a local model recommended for your machine. [See the product plan](docs/PRD.md).
