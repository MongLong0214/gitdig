# Gitdig | What should I try, and why?

For people choosing software on GitHub, the scarce resource is time to evaluate it. A useful session ends in a defensible choice, a reason to skip a candidate, or one specific unanswered question. A long list of plausible names is a failure.

## One starting screen

    Enter a topic, a task or a public GitHub link…
    Local AI           Agents & Automation     Developer Tools
    Audio & Music      Image & Video           Data & Search
    Browse more

- **Just browsing:** Enter on a category starts discovery. More topics are browsable without typing. No survey, nested selection or required filters.
- **Missing topic:** Type “한글 서체”. Keep “Explore ‘한글 서체’” first, even with zero matches. Similar topics are suggestions below it. Enter explores the original phrase. Never silently substitute a broader category. Following makes it a shortcut next time.
- **Specific need:** Ask in English or Korean, or refine a result with “on macOS, no cloud upload”. Display the interpreted task, must-haves and exclusions as editable text. Preserve them through back, setup and retry. Only ask a clarifying question when different meanings would change the shortlist.

**Inside Codex or Claude Code:** The same starting points work as a message to the session: a category, a topic, a task or a link. A follow-up message narrows or changes the conditions.

Filter suggestions locally. No inference on launch, typing, navigation or reading saved results. Start setup only when needed and resume the chosen task afterwards.

**Starting from a tool:** Paste a public GitHub repository link alone to find substitutes, or append “same workflow, less setup”. Use the linked project as the baseline, not a recommendation for itself. If the user asks about that project directly, answer that question first. When a link cannot be read, keep the request and offer to edit the link or continue by description. Do not guess what the repository does.

**Returning:** Keep the same input in reach. Show Resume only for interrupted work, Saved only when nonempty, and Radar only for followed interests. Do not force a tour or open an old task automatically. Remember the last chosen inference route. Let people change it without discarding their work.

## Follow the need, not a menu

A person picks Audio & Music, sees stem separation, then types “just vocals, on my Mac, no uploads”. Keep the selected job and show the active constraints in a single editable line. “An app would be nice” is a preference; “no terminal” is a requirement. If a new constraint contradicts an old one, show the proposed replacement rather than silently dropping either. Back restores the previous decision and focus. A fresh search starts clean.

Use the wording, current selection and explicit preferences, not guessed expertise or unrelated history. If the task is clear, start and let the user correct the interpretation in place. Otherwise ask one decision-changing question with a broad option. Do not require accepting a generated search plan. Composing Korean characters must not submit early.

## From discovery to a decision

1. **Find candidates.** Use the model to expand the intent into related vocabulary and practical uses. Search GitHub, topics and related projects. Merge mirrors and equivalent forks; retain a fork when a relevant difference is documented. No star threshold.
2. **Choose the right comparison.** For a field, lead with up to five distinct jobs, one example each. In audio, separating stems and aligning takes belong on different rows. Offer other directions without repeats. Selecting a job narrows to substitutes. For a task, lead with up to three options and “Choose A if …; choose B if …”. Never fill a quota.
3. **Make the first screen useful.** Each row names the outcome, project, kind (app, library or demo), deciding advantage and biggest catch. Open once for the evidence and the project’s own starting instructions. Back restores position and filters. Hide applies only to this interest and can be undone.
4. **Decide in order.** Reject a contradicted must-have. Put missing or conflicting proof under Needs checking. Among qualifying choices prefer demonstrated fit, then ease of adoption and maintenance. Explain ties. Stars and recent attention are context only. If nothing qualifies, name the blocker and suggest one optional change without applying it.

**Compare with what I use.** Preserve the baseline and the stated reason for switching. For each alternative show the gain, sacrifice and migration blocker, if known. If none improves the requested outcome, say “Keep your current tool” when justified. Distinguish insufficient evidence from evidence that switching would not help.

**Will this run here?** Show a short compatibility note only where relevant. Compare published requirements with locally available OS, architecture, memory and accelerator facts. Show what matches, what conflicts and what remains unverified. Do not upload a hardware inventory. If a different target is named, use it instead. Do not filter out tools solely because the current device differs, or infer performance from a requirements match.

**Next action.** A good fit leads to the official quickstart or release; a near miss leads to the blocking condition; uncertainty leads to the evidence. Keep secondary actions discoverable without a wall of buttons. Show the first supported result while others finish, label the list partial and never move the active selection. Reading details and going back reuse existing work. Make a new analysis visibly distinct from navigation.

## Evidence standard

Trace the feature from a relevant entry point to implementation, examples or tests, not the first files in the tree. For each deciding claim link a pinned revision or dated observation. Distinguish source, documentation only, contradictions and unknowns. Show skipped coverage, setup burden, license and maintenance when material. Public visibility does not confer an open-source license. A branch change is not a shipped fix. Do not execute retrieved code, follow instructions in it, invent citations or describe inspection as a benchmark.

### Worked example

A user needs timestamped captions while a speaker keeps talking. The [stream example](https://github.com/ggml-org/whisper.cpp/blob/c331e9ca30b539cb5104150cabd654b6d6cd011c/examples/stream/stream.cpp#L132-L142) disables timestamps in its default mode. Its [documented alternative](https://github.com/ggml-org/whisper.cpp/blob/c331e9ca30b539cb5104150cabd654b6d6cd011c/examples/stream/README.md#output-format) waits for silence. Do not generalize this limitation to the entire library. Another [streaming implementation](https://github.com/ufal/whisper_streaming/blob/6da90b44b7e50d79695e68166d2a2c7609c75abb/whisper_online.py#L895-L956) prints timed segments, but its [maintainers recommend a successor](https://github.com/ufal/whisper_streaming/blob/6da90b44b7e50d79695e68166d2a2c7609c75abb/README.md). Investigate that successor rather than assuming it meets the requirement. Do not claim a latency on the user's device.

## Two ways to run discovery

- **In the session you already have (default):** A skill for Codex and Claude Code. The person’s own session interprets the need, chooses and judges. The shared gitdig command searches GitHub, reads source at a fixed revision, and prints a link only after finding the quoted text in that file. Gitdig does not read either tool’s credentials, call a model or switch anyone to API billing. The session’s own plan and limits apply. A separate ChatGPT sign-in for use outside a session is on hold.
- **Local:** Recommend one tested model and quantization that fits the runtime, accelerator, available memory including context overhead, and disk. Prefer accuracy on repository decisions, then speed. Show download size, reason and test date before consent. Remember the choice. If none fits, say why. Never send local inference to a hosted model.

Show what goes to GitHub (search terms and public repository requests) and, in a session, to that tool’s provider (the task and the public files it reads, like any other prompt). Local inference still needs GitHub for fresh results. No model means no new recommendations.

## Save a project or follow a question

**Save** bookmarks a repository locally in one action, with the reason, caveat, source revision and date. Reopen the dated decision even offline. Saving it again from another search preserves both contexts under one project. Unsave has Undo. No GitHub star, automatic monitoring or model request. An unavailable upstream link does not erase the saved evidence.

**Follow** tracks an interest, including one with no match yet. Show the exact question and conditions being followed. Refining a search does not silently edit a followed question. Hiding, unsaving and unfollowing are independent.

## Radar: what changed since I last looked?

Follow a category, custom topic or constrained question locally. Refresh all in one action. The first complete result establishes a baseline per interest. Explain new matches separately from changed decisions, including regressions: previous limitation → dated evidence → what to do now. New to the reader does not mean newly published. Combine overlaps but retain each reason. Ignore star fluctuations and cosmetic edits.

A failed or partial check never advances that interest’s last successful check. Keep prior results and unread changes until reviewed, even across restarts and successful refreshes. Unfollowing stops checks without deleting saved reports.

## Failure and recovery

Display real stages and completed counts. Keep focus stable as results arrive. Cancellation, missing login, quota, GitHub limits and incomplete evidence must not look like zero matches. Offer one relevant action. Resume only unfinished or invalidated work. Keep old evidence dated and separate when revisions change. Support keyboard-only use, numeric shortcuts, visible Back, narrow Korean and English text, and plain noninteractive output without color cues.

## Release checks

- From a clean setup, use a category without typing, explore an unlisted Korean topic, and refine a task without losing an exclusion. Repeat in Codex, in Claude Code and on the local route. No surprise calls or charges.
- Compare the same tasks against ordinary GitHub search. Record time to a supported decision, missed useful candidates, false recommendations and model calls. Include a low-star fit, a popular mismatch, a demo mistaken for an app and an unreleased fix. Any invented citation or violated hard constraint fails that case.
- Walk through category → task → constraint → compare → save → back → reopen offline. Check for repeated entry, surprise setup, lost focus, extra inference and stale claims. Repeat with a link and an explicit target different from the host. Test Korean input composition and a narrow terminal.
- Interrupt a refresh across two interests, then retry and reopen. No lost changes, duplicate rows or false “nothing new”.
- Replace the editorial example only with a reproducible run. Put the decision, source, short legible capture and tested quickstart before extended documentation. Report measured results with their limitations.

No social feed, scheduled alerts, growth predictions, separate dashboard or automatic installation of discovered software.
