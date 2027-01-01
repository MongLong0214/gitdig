# gitdig and GitHub search on four tasks

January 1, 2027. We wrote down the questions and the search words first, then ran each question once in Claude Code and once in Codex, without a GitHub token. We did not repeat a run to get a better answer. This is four tasks on one day. It shows where gitdig helped and where it did not, and is no measure of how often.

For GitHub search we typed the whole question, then two short searches, and looked at the first ten repositories. The whole question found nothing in all four tasks.

| Task | GitHub search | gitdig | Result |
|---|---|---|---|
| **A good fit with few stars.** Korean pixel font for a game: fixed width, free for commercial use | `한글 픽셀 폰트` puts [Mulmaru](https://github.com/mushsooni/mulmaru) first (68 stars). Its README offers a fixed-width version under the OFL | Both tools chose [Neo둥근모](https://github.com/neodgm/neodgm) (425 stars) and [Galmuri Mono](https://github.com/quiple/galmuri) (491) | Both fit. **Neither answer mentions Mulmaru** |
| **A popular project that does not fit.** Split a song into stems on my Mac without using the terminal or uploading it | `vocal remover` puts [Ultimate Vocal Remover](https://github.com/Anjok07/ultimatevocalremovergui) first (28,458). Next is a command line tool (1,762) | Claude Code chose Ultimate Vocal Remover. Codex chose [Stem Splitter](https://github.com/hmcelik/stem-splitter) (11) | Both fit. **GitHub search found one just as well.** gitdig added the checks for Mac, terminal and upload |
| **A demo that looks like an app.** An app I can install on Windows that turns one photo into a talking video, offline | `talking photo` shows talkinghead second, the same project Claude Code chose. The rest of both searches is mostly web services, libraries and research code. SadTalker Desktop is in neither | Codex chose [SadTalker Desktop](https://github.com/AnonBOTpl/sadtalker-desktop) (0). Claude Code put [talkinghead](https://github.com/Ampixa/talkinghead) (136) first | **Claude Code failed.** Its first choice is a command line tool installed from PowerShell. It said so, and still counted it as an app to install |
| **A feature that is not released.** Can `fd` use `--strip-cwd-prefix` with an explicit search path? I install it with brew. (Asked in Korean) | `fd find` shows the project, not the answer | Both said the latest release, v10.5.2, cannot and the next one will | Both correct |

## Time and model calls

Seconds until the answer, and calls to the model.

| Task | Claude Code | Codex |
|---|---|---|
| Few stars | 136 s, 10 calls | 65 s, 12 calls |
| Popular mismatch | 123 s, 6 calls | 89 s, 12 calls |
| Demo | 140 s, 6 calls | 96 s, 13 calls |
| Not released | 57 s, 7 calls | 34 s, 7 calls |

A GitHub search takes a second. We did not time a person reading the results.

## What we checked

- Every source link that gitdig printed in these answers opens the quoted line. None was invented.
- We compared the conditions with each project's files, not by running anything.
- SadTalker Desktop has the weakest evidence. The quoted line shows that it works on the computer, not that it never needs the internet.
- In the demo task Claude Code also warned about a repository whose download link leads to a fake release page on another site.
- GitHub search may find other good projects beyond the first ten. We did not judge every result there.

## What changed because of this

The skill now says that a command line tool, a script or a demo page is not an app to install. The results above are from before that change. Asked once more after it, Claude Code put SadTalker Desktop first and marked talkinghead as not an app to install.
