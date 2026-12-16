# Usage plan

Numbers and limits behind this: [USAGE.md](USAGE.md). Nothing here needs a test run.

## Which model

| Chat | Model | Advisor |
|---|---|---|
| Planning a feature | Opus | Don't call it |
| Building from a plan | Sonnet | Once, early |
| Stuck: the same check has failed 3 times | New chat on Opus | Don't call it |
| Small fix | Sonnet | Skip |

Pick the model when the chat starts. Switching mid-chat rewrites the cache.
"Fails 3 times" is a rule of thumb, not something measured.

## Each feature

1. Planning chat. Paste:

   > Plan <feature>. Write docs/plans/<feature>.md: files and functions to change, the steps, and a pass check for each step with exact values. Don't edit code. Don't call the advisor.

2. Read the plan yourself. A wrong plan costs a whole building chat.
3. New chat on Sonnet. Paste:

   > Follow docs/plans/<feature>.md. Don't explore beyond the files it names. Call the advisor once, after reading them. Check with logged values first, then one screenshot. If you stop before it's done, write what's left into the plan file.

4. Done, or back after an hour or more: start a new chat. Don't reopen the old one.

## One-time changes

- [ ] `.claude/settings.json`: `{"autoCompactWindow": 250000}`
- [ ] `CLAUDE.md` with the rules in [USAGE.md](USAGE.md), so you don't have to paste them
- [ ] Turn off unused connectors (Spotify, Gmail, Calendar, Slides, Sheets)
- [ ] Before the next animation feature: build the frame-comparison script

## Checking it works

Note your plan usage percentage before and after each feature, with one line on what the feature was.
After about 5 features you'll see whether it dropped. This costs no usage.
