# gitdig

**Discover open source you didn’t know to search for.**

Ask in the session you already have. Codex: `$gitdig`. Claude Code: `/gitdig`.

> **$gitdig Can I get timestamped captions while someone is still talking?**
>
> Yes. **[WhisperLiveKit](https://github.com/QuentinFuxa/WhisperLiveKit)** supports timestamped captions while someone is still speaking.
>
> | Requirement | Verified in source |
> |---|---|
> | Captions during speech | ✅ [Displays provisional text in real time](https://github.com/QuentinFuxa/WhisperLiveKit/blob/250377055fc1efe4a25b7b7037f8a25ea7467244/whisperlivekit/web/live_transcription.js#L476-L478) |
> | Live timestamps | ✅ [Displays start and end times for each caption line](https://github.com/QuentinFuxa/WhisperLiveKit/blob/250377055fc1efe4a25b7b7037f8a25ea7467244/whisperlivekit/web/live_transcription.js#L490-L491) |
>
> **The catch:** The first provisional words may appear before their timestamps are available.

*A real answer from Codex on a fresh install, January 1, 2027, shortened. We also asked it to answer in English. gitdig found the linked lines in the source. It did not run the app.*

**GitHub search can find it too, if you know to type “streaming asr”.** The question itself returns nothing. “Live captions” and “realtime speech to text” leave it out of their first ten results. [How we compared](#compared-with-github-search)

### No question yet? Just pick a field

Type `$gitdig` or `/gitdig` alone, choose **Audio & Music** from the list, and find out what you could be doing:

| You could | With | The catch |
|---|---|---|
| Turn a recording into MIDI | [NeuralNote](https://github.com/DamRsn/NeuralNote/blob/e993b7d8e89fc1ce8c36fa3ba6722709fd945d5e/README.md?plain=1#L3-L3) | Hardware testing covers only a few computers and GPUs |
| Split a song into stems | [Stem Fission](https://github.com/facebookresearch/stem-fission/blob/5f4ab8b5a12427bba01634497e80f1692f2d6693/stem_fission/cli.py#L65-L65) | The first run downloads model weights |
| Master a mix against a reference | [Matchering](https://github.com/sergree/matchering/blob/d3b3bc2f5a62d7da45e194f70b2f8e37ea4a8803/src/matchering/core.py#L189-L189) | You need a reference track or a saved profile |
| Tune a guitar by ear and on screen | [GuitarTuner](https://github.com/TomSchimansky/GuitarTuner/blob/882a2f0d193d72ba48a864b7fe94fb983e23062d/README.md?plain=1#L10-L10) | Only macOS has a prebuilt app. Windows requires running Python |
| Cut silence from spoken audio | [Silence Removal](https://github.com/mauriciovander/silence-removal/blob/d52bb0d90543f25eae339e6493bb4a7d4871bd98/vad.py#L67-L67) | The script expects two channels and writes each to a separate file |

*The list gitdig printed on the same install. Each link opens the line it checked; for NeuralNote and GuitarTuner that line is documentation.* Your topic isn’t in the list? Type it: `$gitdig Korean typefaces`.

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

**Exploring a field?** You get up to five different things you can do, with one project for each. Pick a number to compare alternatives, add a condition, or say “back”.

**Wondering about a tool you already use?** Paste its GitHub link, with a reason if you have one: `/gitdig https://github.com/openai/whisper same job, easier to install`. You get what you would gain, what you would lose and what blocks the move, or a plain “keep it”.

**Will it run here?** Ask about your computer, or name another one: “on a Windows 10 laptop with 8 GB”. gitdig compares it with what the project publishes and says what matches, what conflicts and what nobody stated. It doesn’t measure speed. For your own computer, your session sees only the system and version, chip, memory and GPU maker.

**Found something for later?** Say “save this”. gitdig keeps the answer on your computer with why you saved it, the commit and the date. Ask “what did I save?” in any session, or run `gitdig saved` offline. It stars nothing on GitHub.

**Nothing fits yet?** Say “follow this question”. Later, ask “what changed?” in any session. gitdig looks at every question you follow and shows only a project that now fits, or a missing feature that is now in a release. Nothing runs in between and nothing notifies you.

**Who does what.** Your session thinks, on the plan you already pay for. gitdig searches GitHub, reads the source at a fixed revision and prints a link only after finding the quoted text in that file. It calls no model and reads no credentials of either tool.

- `gitdig setup` writes one skill file for each tool you have: `~/.claude/skills/gitdig` and `~/.agents/skills/gitdig`. Delete those folders and run `uv tool uninstall gitdig` to remove it. Saved projects and followed questions are in `~/.gitdig`.
- Codex may ask for network access, because its sandbox blocks it by default.
- If you hit GitHub’s rate limit, wait until the retry time shown by gitdig. To stay under it, gitdig reuses a project’s details for an hour and its file list for a day, from your temporary folder. Not on Windows yet.
- From a clone: `uv sync`, then `uv run gitdig --help`. Tests: `uv run pytest`.

Not built yet: running on a local model without Codex or Claude Code.

## Compared with GitHub search

One question, the captions one above, on January 1, 2027. We looked at the first ten repositories GitHub returned for each search.

| You type | What comes back |
|---|---|
| The whole question | Nothing |
| `live captions`, `timestamped captions`, `real time captions timestamps` | No WhisperLiveKit. `live captions` does show caption apps that gitdig did not read, such as [LiveCaptions](https://github.com/abb128/LiveCaptions) for Linux and [AirTranslate](https://github.com/himomohi/AirTranslate) for Mac |
| `realtime speech to text` | No WhisperLiveKit. [RealtimeSTT](https://github.com/KoljaB/RealtimeSTT) is there, but its [live text callback](https://github.com/KoljaB/RealtimeSTT/blob/4eacc9ea4352c54a4b011b7d1d383ed3413d2808/docs/configuration.md?plain=1#L141) is documented as receiving text only |
| `streaming asr` | WhisperLiveKit, second |

This is one question on one day, not a benchmark. [Four more tasks](docs/comparison.md) show what gitdig missed and got wrong, too. gitdig uses the same GitHub search with better words, then reads at most three projects, so it can miss good ones. In Claude Code the same question also gave WhisperLiveKit, and left RealtimeSTT as “needs checking”.

## What’s next

Today, gitdig runs inside Codex or Claude Code. Standalone local model support is planned. [See the product plan](docs/PRD.md).

## License

[MIT](LICENSE)
