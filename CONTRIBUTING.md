# Contributing

```sh
bash scripts/setup_mac.sh
source .venv/bin/activate
python -m pytest -q tests        # runs anywhere, no Mac or API key needed
ruff check . && ruff format .    # style
bash scripts/test_app.sh         # the parts of the Mac app that need no window
bash scripts/build_app.sh        # the Mac app
python scripts/test_real.py      # real apps, a real model, results checked independently
```

## Where things are

| File | What it does |
|---|---|
| `halojump/agent.py` | Takes requests, remembers them, splits big ones into goals |
| `halojump/attempt.py` | Carries out one request, step by step |
| `halojump/evidence.py` | Decides whether it really worked |
| `halojump/planner.py` | Talks to the model; its prompt lives here |
| `halojump/tiers.py` | Finds a control by name without a model |
| `halojump/safety.py` | What needs a yes, and the control modes |
| `halojump/guard.py` | Limits that hold in every mode |
| `halojump/system.py` | Dark mode, volume, Wi-Fi and System Settings pages |
| `halojump/manage.py` | Closing, minimizing, play and pause, without a model |
| `halojump/server.py` | The local engine the Mac app talks to |
| `halojump/backends/macos.py` | Reads and controls Mac apps through Accessibility |
| `app/Sources/Listener.swift` | Turns what the microphone hears into requests |
| `app/Sources/Sentence.swift` | What the words alone say: is it a request, is it finished? |
| `app/Sources/MicKeeper.swift` | Keeps the microphone alive |

## Rules that keep it good

1. **Nothing written for one app.** Fix the general cause. If Discord breaks, find what Discord has in common with others.
2. **No fixed waits.** Wait for a condition, with a ceiling.
3. **Done means proven.** Never count text Halo Jump typed itself, or search results, as success.
4. **Safety lives in code, not in the prompt.** A model can ignore a prompt.
5. **Every bug fix comes with a test** that fails without it.

## Reporting a request that went wrong

Say what you asked, what happened, and what should have. Matching lines from `~/.halojump/logs/steps.jsonl` help a lot,
but they can hold names and message text, so read them before you post.

## Reporting a security problem

Use GitHub's private "Report a vulnerability" button instead of a public issue.
