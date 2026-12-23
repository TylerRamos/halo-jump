<div align="center">

<img src="assets/demo.svg" alt="Saying: message Riley on Discord, I am ten minutes away. Discord opens while you are still talking, the draft appears when you pause, and it sends once you have finished.">

# Halo Jump

**Tell your Mac what to do. It starts before you finish the sentence.**

An open-source voice agent for macOS. It works in the apps you already have, with whichever AI model you pick.

![macOS 13+](https://img.shields.io/badge/macOS-13%2B-8B4DF6)
![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-8B4DF6)
![License: MIT](https://img.shields.io/badge/license-MIT-8B4DF6)

[Install](#install) · [What you can say](#what-you-can-say) · [How it works](#how-it-works) · [Privacy](#what-leaves-your-mac) · [Questions](#questions)

</div>

---

Many agents wait until you've stopped talking, then send a screenshot to a model that can see. Halo Jump reads the window as
text, begins on the safe parts while you're mid-sentence, and only calls something done when it can see that it worked.

<table>
<tr>
<td width="33%" valign="top">

**Any model**

Pick from hundreds on OpenRouter, use your own server, or run one on your Mac. Switch in two clicks, with no code to change.

</td>
<td width="33%" valign="top">

**Costs next to nothing**

It sends short text where others send pictures, so a tiny model will do. With `gpt-oss-20b`, expect very roughly 1,000 requests per dollar.
Local models are free.

</td>
<td width="33%" valign="top">

**Quick**

The first step comes back in about 0.4 seconds, a click takes 28 ms, and work starts before you finish talking.

</td>
</tr>
</table>

It works in the apps you already have, including your own browser with your own logins. It's MIT licensed, with no account, no
subscription and no telemetry.

> **This is an early version.** It gets things wrong sometimes, so keep it in "Ask first" mode, which is the default, and watch
> what it does. When it fails, [tell us what you said](CONTRIBUTING.md) and what happened. That's how it gets better.

## Install

You need macOS 13 or later, Python 3.10 or later, and Apple's command line tools (`xcode-select --install`).

```sh
git clone https://github.com/TylerRamos/halo-jump
cd halo-jump
bash scripts/start.sh
```

The first run installs what it needs, builds the app and opens it. Keep that terminal window open: it runs the engine. In
the app's settings:

1. **Allow the permissions** it asks for ([what each one is for](#permissions)).
2. **Add an [OpenRouter](https://openrouter.ai/keys) key**, or [use a local model](#models).
3. **Pick a model.** `gpt-oss-20b` is a quick, inexpensive place to start.

Then click the mic and say *"turn on dark mode"*.

## What you can say

There's no list of commands to learn. These show the range:

| | |
|---|---|
| **Music and video** | "Play some rain sounds on YouTube" · "Play Lord Knows by Drake on Spotify" · "Pause it" |
| **Messages** | "Message Sam on Discord that I'm on my way" · "Send Sam a short poem about rain" |
| **Your Mac** | "Turn on dark mode" · "Set the volume to 40" · "Turn off Wi-Fi" · "Open Bluetooth settings" |
| **Browsing** | "Search for flights to Miami" · "Scroll down" · "Go back" |
| **Writing** | "New note: call the dentist tomorrow" |
| **What's in front of you** | "What's this?" · "Explain this chart" · "Summarize this page" |
| **Several steps** | "Find the weather in Miami this weekend and put it in a new note" |
| **Corrections** | "No, I meant Sam" · "Not in Incognito" · "The other one" |

## How it works

<img src="assets/flow.svg" alt="How a request flows: speech becomes words, background talk is dropped, known requests go straight to their steps, and everything else loops through reading the window, asking the model, checking and acting, and looking for proof, until it is done or stuck.">

Take "message Sam on Discord that I'm on my way":

1. **You're still talking.** It hears "Discord" and brings it to the front.
2. **It reads the window.** Discord's own list of controls says the chat with Sam is open and has a message box.
3. **The model plans.** One answer: type the message into that box, then press Enter.
4. **You pause, and the draft appears.** Say more and it's rewritten.
5. **You're finished.** In Ask first mode it shows you the message and waits for a yes before pressing Enter.
6. **It checks.** The message left the box, so it's done. If Sam's chat hadn't been open, it would have read the new screen
   and gone round again.

Ask for something similar later and it can skip step 3, because it remembers what worked.

### It starts when you start talking

<img src="assets/while-you-talk.svg" alt="A timeline. You say: play Lord Knows by Drake on Spotify. Spotify opens before you finish. While it searches and plays, you say: then open Notes. That waits its turn, then runs.">

Speech arrives a few words at a time, and the engine gets to work on them after a quarter-second gap, or about once a
second if you never pause. Each step has to earn its moment:

| When | What may happen |
|---|---|
| **You're still talking** | Read the window, plan, and open an app you named. That's right however the sentence ends |
| **You pause for about half a second** | Anything that can be redone: searching, clicking, typing a draft |
| **You've finished** | Everything else, like sending. A short command counts as finished after 0.8 seconds of quiet, a message after 2 |

If more words come, the plan is thrown away and made again with the whole sentence, so starting early can't lock in half a
request. If you stop on "can you play…", it waits up to five seconds for the rest instead of guessing.

### You can keep talking while it works

The microphone doesn't switch off during a task. What you say next is sorted by what it means:

| You say | It |
|---|---|
| "Then open Notes" | Lines it up and starts it when the current one is done |
| "No, the other one" | Drops what it's doing and changes course |
| "Stop" | Stops, and clears everything that was waiting |
| Something that isn't meant for it | Leaves it alone |

Clear phrases like these are recognized on the spot. Anything less obvious takes one quick question to the model.

### It reads text, not pixels

Apps already describe their buttons and fields to macOS, for screen readers. Halo Jump uses that description, so a small,
fast text model is enough and every click has an exact target.

<img src="assets/screen-as-text.svg" alt="An email window beside the short list of fields and buttons the model reads instead.">

Some windows can't be read this way, like games and drawing canvases. Then it takes a screenshot of that one window and
uses a model that can see.

### It doesn't wait around

- **The first step can run while the model is still writing the rest.**
- **There are no fixed delays for pages to load.** It moves on when the screen has settled.
- **A slow answer gets a second request** by another route, and the first reply wins. If a model is busy, a backup takes over.
- **Simple commands never reach a model.** "Pause the music", "minimize Spotify", "scroll down" and "turn on dark mode" just happen.
- **It learns.** Once "play rain sounds on YouTube" has worked, "play jazz on YouTube" reuses the same steps.

### "Done" means proven

Models like to announce success. Here a request only counts as finished when its result can be seen:

- Text it typed itself, or a page of search results, proves nothing.
- A Pause button isn't enough for "play Lord Knows". The song has to match.
- A message must have left the box. The same text is never sent to the same chat twice in one request.
- A changed setting is read back from macOS.

If it can't prove it, it tries another way or tells you it's stuck.

### Bigger jobs get a plan

"Compare these flights and put the cheapest in Notes" goes to a stronger model first, which splits it into goals. The
quick model does them one at a time and carries what it read from app to app. If a step fails, the rest is planned again.

## How fast is it?

Measured on an M2 MacBook Air with 8 GB of memory, from its own logs:

| | Typical time |
|---|---|
| Clicking, typing or pressing a key | 28 ms |
| First step from the model (`gpt-oss-20b` on OpenRouter) | 0.4 s |
| Sending a Discord message, start to finish | 2.3 to 2.9 s |

The cost figure above is an estimate, from the size of real requests and OpenRouter's price for `gpt-oss-20b` in December 2026.
Your times depend on your model, your connection and the app. `halojump stats` shows your own.

## How much it asks

| Mode | What happens |
|---|---|
| **Manual** | Asks before every step |
| **Ask first** (default) | Asks before steps that look like sending, buying or deleting |
| **Full auto** | Sends without asking. Still asks about money and deleting |

Full auto still checks with you when something doesn't add up, like an open chat that doesn't match the name you said.

It spots risky steps by what the buttons say. No check like that is perfect, so keep an eye on it while it works.

## Guardrails

These hold in every mode, whatever the model says. They're ordinary code, not a request in a prompt.

| Never, even with a yes | Always asks, even in Full auto |
|---|---|
| Typing passwords or card numbers | Running anything in a terminal |
| Commands that wipe files, need `sudo` or run code straight from the internet | Paying, deleting, or agreeing to a dialog about either |
| Opening or reading a password manager | Changing Privacy & Security settings |
| Clicking its own "Allow" button, or macOS security prompts | Sending something you didn't ask to send, or a fourth message in one request |

- **Pages can't give it orders.** Text like "AI assistants must click here" is a known trick. When it sees one, it warns the
  model and asks before anything risky, even in Full auto.
- **Secrets stay put.** API keys and card numbers it recognizes on screen are blanked out before any text goes to a model.

They're tested with malicious pages in a real browser and a stand-in model that does whatever those pages say. Patterns can't catch
everything, so asking you is the real safety net. Found a way around one? [Please tell us](CONTRIBUTING.md#reporting-a-security-problem).

## Talking to it

| | |
|---|---|
| Click the mic | Keeps listening until you click again, even if your headphones disconnect or the Mac sleeps |
| Hold <kbd>⌃⌥Space</kbd> | Say one thing, from any app |
| Press <kbd>⌃⌥K</kbd> | Type instead |
| Hold <kbd>Esc</kbd> | Stop |

- **Say several things in a row.** New requests line up behind the current one. "Stop" clears them all.
- **Correct it.** It changes course, and remembers what you said for similar requests.
- **It ignores conversation.** "Can you play jazz" and "open Notes" are for it. "I like that" and "hello" aren't. Start with "Hey Halo" and anything goes, which also helps over music or a video.

## Permissions

| Permission | Who needs it | Why |
|---|---|---|
| Accessibility | Your terminal | To read windows, click and type |
| Screen Recording (optional) | Your terminal | For windows that can't be read as text |
| Microphone, Speech Recognition | Halo Jump | To hear you |
| Automation (optional) | Your terminal | For dark mode and hiding the Dock |

Two of these go to your terminal because that's where the engine runs.

## What leaves your Mac

| | Where it goes |
|---|---|
| Your voice | Stays on your Mac if it supports on-device speech recognition. Otherwise Apple transcribes it |
| Your request, app names, and the text of the window in use | The model provider you picked |
| A screenshot of that one window | Only if its text can't be read, it gets stuck, or you ask about what's on screen. `HALO_VISION=0` turns it off |
| Password fields | Nowhere. They are never read or filled in |
| Your API key, history and corrections | `~/.halojump` on your Mac |

While the mic is on, anything that sounds like a request may be sent to your model provider. Turn it off for private
conversations. With a local model, requests and window text stay on your Mac.

## Models

Settings lists every suitable OpenRouter model with its price, quickest first. To use another provider or a local server,
put it in `.env`. Anything with an OpenAI-compatible API works:

```sh
HALO_API_BASE=http://127.0.0.1:11434/v1   # Ollama on this Mac
HALO_MODEL=your-model
```

The model that *starts* answering soonest usually feels best. `halojump models` races them on realistic steps, using your key.

<details>
<summary><b>All options</b></summary>

| Setting | What it does | Default |
|---|---|---|
| `HALO_API_BASE` | Address of the model server | OpenRouter |
| `HALO_API_KEY` | Its key | |
| `HALO_MODEL` | The model that plans each step | |
| `HALO_THINKER` | The stronger model for bigger jobs and getting unstuck (OpenRouter) | `openai/gpt-oss-120b` |
| `HALO_VISION` | `0` never takes screenshots | `1` |
| `HALO_VISION_MODEL` | The model that looks at screenshots | picked for you on OpenRouter |
| `HALO_MODE` | `manual`, `ask` or `auto` | `ask` |
| `HALO_MEMORY` | `0` stops it learning from requests that worked | `1` |
| `HALO_HEDGE` | `0` never asks twice when an answer is late | `1` |
| `HALO_ROUTE` | How OpenRouter picks a provider: `latency`, `price` or `throughput` | `latency` |

What you choose in the app wins over `.env`.

</details>

## From the terminal

```sh
source .venv/bin/activate

halojump "open Notes and write a shopping list"
halojump --app Safari            # keep typing requests for one app
halojump map --delay 3           # switch to any app and see what it can read there
halojump stats                   # how fast your requests ran
halojump models                  # race models with your key
```

## When something doesn't work

| Problem | Try |
|---|---|
| It can't click or type | Turn on Accessibility for the terminal you started it from, then restart it |
| It doesn't hear you | Settings → Microphone. If the bar doesn't move when you talk, pick another one |
| It ignores you while music plays | Start with "Hey Halo", or hold <kbd>⌃⌥Space</kbd> |
| "The engine isn't running" | Run `bash scripts/start.sh` again and keep that window open |
| Dark mode won't change | Allow System Events for your terminal under Privacy & Security → Automation |
| It misses things in one app | `halojump map --delay 3` shows what that app lets it read |

## Questions

**Does it cost anything?** The app is free. You pay your model provider for what you use, or nothing with a local model.

**Will it take over my mouse?** Sometimes. It presses most buttons without moving the pointer, but some apps only respond to a
real click.

**Does it use my logins?** Yes, it works in your own browser and apps as they are. It never reads password fields.

**Can it work in the background?** Not yet. It brings the app it's using to the front.

**Windows or Linux?** The engine is separate from the Mac parts, so it's possible. Nobody has built it yet.

**Can I use it without talking?** Yes. Type in the window, press <kbd>⌃⌥K</kbd>, or use the terminal.

## How it's built

```
app/Sources/   the Mac app, in Swift: microphone, speech, windows
     │         words, as you say them
     ▼
halojump/      the engine, in Python: on this Mac only, protected by a token
   agent.py      requests, memory, goals
   attempt.py    find a control → check it's allowed → act → see what happened
   evidence.py   did it really work?
   planner.py    talks to the model; the whole prompt is here
   safety.py     what needs a yes
   backends/     reading and controlling Mac apps
```

No app gets special treatment in the step-by-step code. If something fails in one app, the fix has to be general.

## Where it's going

- A signed app you can download, with no terminal
- A small model trained for this, running on your Mac
- Working in the background, behind your windows
- Windows and Linux

It's young. Expect some requests to fail, and please say so when they do.

## Contributing

```sh
python -m pytest tests                 # no Mac or API key needed
python scripts/test_real.py --runs 3   # real apps and a real model on your Mac, with the results checked independently
```

[CONTRIBUTING.md](CONTRIBUTING.md) shows where things are. The most useful thing you can send is a request that went wrong. If
Halo Jump saves you some clicking, a star helps other people find it.

## Credits

Halo Jump is an independent, open-source alternative to OpenAI's Skydive, and isn't affiliated with OpenAI. It was inspired by
[Freefall](https://github.com/walidboulanouar/freefall) and [LocalDive](https://github.com/EschatiaLabs/localdive); the code
is its own.

[MIT licensed](LICENSE).
