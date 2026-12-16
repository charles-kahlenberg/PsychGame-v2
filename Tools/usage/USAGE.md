# Where the usage goes, and how far it can come down (2026-12-13)

Source: 65 session logs, 5,056 requests, replayed by `usage_sim.py` (raw output: `results-2026-12-13.txt`).
Dollars are API list prices, used as a stand-in: Anthropic does not publish how subscription limits weigh cached tokens.
The replay reproduces the recorded cost within 3%.

## What you pay for

| Part | Share |
|---|---|
| Re-reading the conversation on every step (cache reads) | 47% |
| Writing new content into the cache | 33% |
| Output, including reasoning | 19% |

- The median step resends 170k tokens. The largest sent 603k.
- About 90% of past requests ran on Opus 5.5. Sonnet 5.5 is exactly half the price per token, so your switch already halves the main model's cost. None of the savings below include that.
- Reasoning is not the main cost. Removing all of it saves at most about 9%.
- Screenshots themselves are not the main cost (11% of steps, about 6% of cost in their results). The build-check-fix loop around them may be: see the limits below.

## Levers

Same work, same number of steps. Percentages are of past Opus cost and overlap, so they do not add.

| Lever | Saves | Quality risk |
|---|---|---|
| Start a new session when coming back after 1 hour or more (the cache has expired) | 13% | Low with a handoff note |
| Compact at 250k | 11% | Some: detail is lost in summaries |
| Both | 15% | |
| Both, plus 10k less startup context (the 10k is assumed, not measured in the desktop app) | 19% | |
| Batch independent read-only calls | at most 3% | None |
| Cap every tool result at 2k tokens | at most 5% | Some |
| Cut reasoning | at most 9% | High |

## The advisor is now the biggest single item you control

The advisor reads the whole conversation uncached, at Opus prices, on every call.
Average Sonnet session: $3.46 without it.

| Advisor use | Added | Share of total |
|---|---|---|
| 1 call, early | $0.54 | 13% |
| 2 calls, early | $1.08 | 24% |
| 1 mid + 1 at the end (its default instructions) | $1.74 | 33% |

Calling it early costs much less than calling it late. Dropping the final review saves money but also drops a check.
Sonnet with 2 advisor calls ($5.20) is still cheaper than Opus alone ($6.92).
These are projections: the logs hold only 4 advisor calls.

## Your plan-then-execute idea

It works, but not for the reason you expected. Reasoning saved is small. The gain is that the executing session starts small and runs on Sonnet.
A new session spends a median 28k tokens (p75: 47k) getting oriented before its first edit, so a plan should name files, functions and acceptance checks to shorten that.

## The limits

- **Compaction threshold:** swept from 90k to 600k. The curve bottoms out between 200k and 300k and is flat there. Lower costs more, because of re-reading after each compaction. At the p75 re-read cost the best point moves to 300k.
- **How history is handled (compacting, splitting sessions):** floor of $270 against $450 (-40%) for past work. That is output, plus each new token written once, plus only the startup context re-read. No such scheme beats it with the same steps and output.
- **Fewer build-check-fix rounds:** at most 47% of all past spend. That is everything after a session's first check (browser, screenshot or Unity build) as cache reads and output, as if every change were right first time. This is a loose ceiling: it also counts later work in the same session that was needed anyway, so the real figure is lower. It overlaps with the 40% above.
- **Realistically reachable without touching the loop:** about -19% on top of Sonnet.
- **Not proven:** that quality stays the same (logs cannot measure it), and how much of the 47% better checking could actually recover.

The biggest untested change is a small script that compares captured frames and returns numbers, so a check costs one step instead of several screenshot steps. No such script exists in the repo yet. Build it for the next animation feature and compare that session's cost.

## Proposed changes (not applied)

1. `.claude/settings.json` in this project: `{"autoCompactWindow": 250000}`
2. A project `CLAUDE.md`:

```markdown
- One feature per session. Before stopping, write HANDOFF.md: done, next, files touched, how to verify.
- A plan lives in docs/plans/<feature>.md and names files, functions and acceptance checks. When given one, follow it; do not re-explore.
- Search with Grep, then Read only the needed range. Do not cat whole files.
- Send independent reads in one message.
- Verify with numbers first (logged values, measured positions and timings); screenshot to confirm, not to search.
- Call the advisor early, while the session is small.
- When compacting, keep: the plan path, files changed, failing checks.
```

The end-of-task advisor review is your call: it costs about $1 per session at the end, against $0.54 for an early call. I left it on.

3. Yours to switch: turn off connectors this project never uses (Spotify, Gmail, Calendar, Slides, Sheets) in the session's connector menu. In a command-line test, turning off all MCP servers saved 6k of 49k startup tokens; ponytail 3k, skills 3k, the Cloudflare plugin 1k. The desktop app starts at about 72k and was not measured this way.

## Sources

- [Maximizing the value of your Claude Code sessions](https://claude.com/blog/maximizing-the-value-of-your-claude-code-sessions)
- [Prompt caching](https://code.claude.com/docs/en/prompt-caching), [context window](https://code.claude.com/docs/en/context-window), [advisor](https://code.claude.com/docs/en/advisor), [costs](https://code.claude.com/docs/en/costs), [pricing](https://platform.claude.com/docs/en/about-claude/pricing)
