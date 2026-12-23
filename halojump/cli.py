"""Command line: halojump "task", halojump map, halojump bench, halojump stats."""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import time
from pathlib import Path

from . import __version__, settings

BENCH_PAGE = Path(__file__).with_name("bench_page.html")


def load_env() -> None:
    """Read KEY=VALUE lines from ./.env and ~/.halojump/config.env (existing env vars win)."""
    for path in (Path.cwd() / ".env", Path.home() / ".halojump" / "config.env"):
        if not path.is_file():
            continue
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip().removeprefix("export ").strip()
            os.environ.setdefault(k, v.strip().strip('"').strip("'"))
    settings.apply()  # what you picked in the app wins


def make_backend(args):
    if args.browser or platform.system() != "Darwin":
        from .backends.browser import BrowserBackend

        return BrowserBackend(start_url=args.url or "about:blank", headless=args.headless)
    from .backends.macos import MacBackend

    return MacBackend(app=args.app, need_permission=getattr(args, "cmd", "") != "serve")


class Setup:
    """What the app's settings can change while the engine runs."""

    def __init__(self, agent):
        self.agent, self._models, self._read_at = agent, None, 0.0

    def info(self) -> dict:
        # A model picked just now takes over at the next request, but it's already the chosen one.
        p = self.agent.next_setup[0] if self.agent.next_setup else self.agent.planner
        base = settings.api_base()
        return {
            "mode": self.agent.mode,
            "model": p.model if p else "",
            "provider": base.split("/")[2] if "://" in base else "",
            "key": settings.masked(os.environ.get("HALO_API_KEY", "")),
            "has_key": bool(os.environ.get("HALO_API_KEY")) or "127.0.0.1" in base or "localhost" in base,
        }

    def models(self) -> dict:
        from . import catalog

        base = settings.api_base()
        if self._models is None or time.monotonic() - self._read_at > 3600:
            self._models = catalog.fetch(base, os.environ.get("HALO_API_KEY", ""))
            self._read_at = time.monotonic()
        return {
            "models": [{k: v for k, v in m.items() if k != "supports"} for m in self._models],
            "current": catalog.base_id(self.info()["model"]),
        }

    def set_model(self, model: str) -> None:
        known = {m["id"]: m for m in self._models or []}.get(model, {})
        os.environ["HALO_MODEL"] = model
        settings.save({"model": model, "supports": known.get("supports"), "sees": bool(known.get("vision"))})
        self._rebuild()

    def set_mode(self, mode: str) -> None:
        from .safety import MODES

        if mode not in MODES:
            raise ValueError(f"Pick one of: {', '.join(MODES)}.")
        settings.save({"mode": mode})
        self.agent.mode = mode  # applies from the next step, even mid-task

    def set_key(self, key: str) -> None:
        settings.save({"api_key": key})
        settings.apply()
        self._models = None
        self._rebuild()

    def _rebuild(self) -> None:
        """A new planner for the next request; one already running keeps the old one until it ends."""
        planner = make_planner()
        if planner is not None:
            planner.about = getattr(self.agent, "about", "")
        self.agent.next_setup = (fit(planner), vision_model())


def fit(planner):
    """Send the picked model only what it understands. Remembered with the pick, so it holds after a restart."""
    saved = settings.load()
    if planner is not None and saved.get("model") == planner.model and saved.get("supports") is not None:
        can = set(saved["supports"])
        if not {"reasoning", "reasoning_effort"} & can:
            planner.reasoning = ""
        planner.json_mode = "response_format" in can
    return planner


def vision_model():
    """The model for screenshots: None for never, "" for the same one that plans."""
    if os.environ.get("HALO_VISION", "1") == "0":
        return None
    picked = os.environ.get("HALO_VISION_MODEL")
    if picked is not None:
        return picked
    saved = settings.load()
    if saved.get("sees") and saved.get("model") == os.environ.get("HALO_MODEL"):
        return ""
    if "openrouter.ai" in settings.api_base():
        return "thinkingmachines/inkling-2-small-20261107:nitro"  # fastest image-capable model in our race
    return None


def make_planner():
    from .planner import Planner

    model = os.environ.get("HALO_MODEL", "")
    if not model:
        return None
    base = settings.api_base()
    # Thinking at length takes a model from half a second to two, and small steps don't need it.
    brief = "low" if "openrouter.ai" in base else ""
    return Planner(
        base,
        model,
        api_key=os.environ.get("HALO_API_KEY", ""),
        reasoning=os.environ.get("HALO_REASONING", "").strip() or brief,
    )


def summarize(result) -> None:
    recs = result.records
    fast = sum(1 for r in recs if r.tier in ("exact", "fuzzy", "focused", "-"))
    print(f"\n{'✓' if result.ok else '•'} {result.message}")
    print(
        f"  {len(recs)} steps · {fast} without a model · {result.planner_calls} planner calls · "
        f"{result.total_ms / 1000:.2f}s total"
    )


def make_agent(backend, ks):
    from .agent import Agent

    context, about, installed = None, "", []
    if backend.name == "macos" and os.environ.get("HALO_APPS", "1") != "0":
        from . import apps, system

        installed = apps.scan()  # cached; only re-read when an Applications folder changes
        backend.schemes = {sch: a["name"] for a in reversed(installed) for sch in a["schemes"]}
        about = apps.overview(installed)
        pages = system.pages()
        backend.pages = pages
        backend.find_app = lambda said: apps.find(said, installed)
        context = lambda task: "\n\n".join(x for x in (apps.hint(task, installed), system.hint(task, pages)) if x)  # noqa: E731
    agent = Agent(
        backend,
        planner=fit(make_planner()),
        killswitch=ks,
        vision_model=vision_model(),
        vision_below=int(os.environ.get("HALO_VISION_BELOW", "8")),
        context=context,
    )
    agent.about = about
    if "openrouter.ai" in settings.api_base():
        from . import think

        agent.thinker = os.environ.get("HALO_THINKER", think.THINKER)
    if installed:
        agent.destination = lambda task: apps.destination(task, installed)
        agent.named_apps = lambda task: [a["name"] for a in apps.named(task, installed)]
    if agent.planner is not None:
        agent.planner.about = about
    return agent


def cmd_serve(args) -> int:
    from .safety import KillSwitch
    from .server import Engine, start_http, write_token

    backend = make_backend(args)
    ks = KillSwitch()
    has_ks = ks.start()
    agent = make_agent(backend, ks)
    planner = agent.planner
    info = {"model": planner.model if planner else "", "version": __version__}
    token = write_token()
    port = int(os.environ.get("HALO_PORT", "8765"))
    engine = Engine(agent, ks, Setup(agent))
    try:
        httpd = start_http(engine, port, token, info)
    except OSError:
        print(f"✗ Port {port} is busy: is another Halo Jump engine already running? (set HALO_PORT to change it)")
        return 1
    print(
        f"Halo Jump engine {__version__} · {backend.name} · planner {info['model'] or 'none'} · "
        f"http://127.0.0.1:{port} · " + (ks.hint if has_ks else "") + " · Ctrl+C to quit"
    )
    try:
        engine.work()
    except KeyboardInterrupt:
        print("\nEngine stopped.")
    finally:
        httpd.shutdown()
        ks.stop()
        backend.close()
    return 0


def cmd_run(args) -> int:
    from .planner import PlannerError
    from .safety import KillSwitch

    backend = make_backend(args)
    ks = KillSwitch()
    has_ks = ks.start()
    agent = make_agent(backend, ks)
    planner = agent.planner
    where = (
        f" · planner {planner.model} @ {planner.url.split('/')[2]}"
        if planner
        else " · no planner (simple commands only)"
    )
    print(f"Halo Jump {__version__} · {backend.name}{where} · " + (ks.hint if has_ks else "Ctrl+C to stop"))
    try:
        if args.task:
            summarize(agent.run(" ".join(args.task)))
        else:
            while True:
                try:
                    task = input("\nhalojump> ").strip()
                except EOFError:
                    break
                if task in ("exit", "quit"):
                    break
                if task:
                    ks.stopped.clear()
                    try:
                        summarize(agent.run(task))
                    except PlannerError as exc:
                        print(f"\n✗ {exc}")
    except KeyboardInterrupt:
        print("\nStopped.")
    except Exception as exc:
        from .planner import PlannerError

        if not isinstance(exc, PlannerError):
            raise
        print(f"\n✗ {exc}")
        return 1
    finally:
        ks.stop()
        backend.close()
    return 0


def cmd_map(args) -> int:
    backend = make_backend(args)
    try:
        if args.delay:
            print(f"Reading the screen in {args.delay}s… switch to the app you want.")
            time.sleep(args.delay)
        t = time.perf_counter()
        screen = backend.snapshot()
        ms = (time.perf_counter() - t) * 1000
        print(screen.text(max_lines=args.lines))
        chars = len(screen.text(max_lines=10_000))
        print(f"\n{len(screen)} elements · read in {ms:.0f}ms · ~{chars // 4} tokens as text")
        st = getattr(backend, "stats", None)
        if args.profile and st:
            n = max(1, st["nodes_read"])
            print(
                f"profile: {st['nodes_read']} attribute reads · {st['batched']} batched · "
                f"{st['one_by_one']} one-by-one · {ms * 1000 / n:.0f}µs per read"
            )
    finally:
        backend.close()
    return 0


def cmd_bench(args) -> int:
    """Click the moving target as many times as possible: the blue-squares test, read from page structure."""
    from .backends.browser import BrowserBackend
    from .tiers import resolve

    backend = BrowserBackend(start_url=BENCH_PAGE.resolve().as_uri(), headless=args.headless)
    try:
        backend.page.wait_for_selector("#grid button")
        times, resolves = [], []
        screen = backend.snapshot()
        end = time.perf_counter() + args.seconds
        while time.perf_counter() < end:
            t = time.perf_counter()
            res = resolve("target", screen.elements)
            resolves.append(res.ms)
            if res.element is None:
                screen = backend.snapshot()
                continue
            backend.click(res.element)
            screen = backend.snapshot(screen)
            times.append((time.perf_counter() - t) * 1000)
        hits = backend.page.evaluate("window.hits")
        print(f"Blue-squares test · {args.seconds}s · structure only, no screenshots, no model")
        print(f"  hits: {hits}  ({hits / args.seconds:.1f} per second)")
        if times:
            print(
                f"  per action: median {statistics.median(times):.1f}ms · "
                f"p95 {sorted(times)[int(len(times) * 0.95) - 1]:.1f}ms"
            )
            print(f"  decision only: median {statistics.median(resolves):.2f}ms")
    finally:
        backend.close()
    return 0


def cmd_models(args) -> int:
    from .modelbench import DEFAULT_MODELS, run

    base = settings.api_base()
    key = os.environ.get("HALO_API_KEY", "")
    if "openrouter.ai" not in base or not key:
        print(
            "This test uses OpenRouter. In .env set HALO_API_BASE=https://openrouter.ai/api/v1 "
            "and HALO_API_KEY=<your key>."
        )
        return 1
    models = [m.strip() for m in args.models.split(",")] if args.models else DEFAULT_MODELS
    run(base, key, models, runs=args.runs, reasoning=args.reasoning)
    return 0


def cmd_stats(args) -> int:
    path = Path.home() / ".halojump" / "logs" / "steps.jsonl"
    if not path.is_file():
        print("No logs yet. Run some tasks first.")
        return 0
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    by_tier: dict[str, list[float]] = {}
    for r in rows:
        total = r["resolve_ms"] + r["act_ms"] + r["settle_ms"] + r.get("plan_ms", 0)
        by_tier.setdefault(r["tier"], []).append(total)
    fast = sum(len(v) for k, v in by_tier.items() if k in ("exact", "fuzzy", "focused", "-"))
    print(f"{len(rows)} logged steps · {100 * fast / max(1, len(rows)):.0f}% handled without a model call\n")
    print(f"{'tier':<10}{'steps':>7}{'median ms':>12}")
    for tier, vals in sorted(by_tier.items(), key=lambda kv: -len(kv[1])):
        print(f"{tier:<10}{len(vals):>7}{statistics.median(vals):>12.0f}")
    return 0


def main(argv=None) -> int:
    load_env()
    p = argparse.ArgumentParser(prog="halojump", description="Fast local computer use.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd")

    def common(sp):
        sp.add_argument(
            "--browser",
            action="store_true",
            help="use Halo Jump's own separate Chromium (not needed for your own browser on macOS)",
        )
        sp.add_argument("--url", help="page to open first (browser mode)")
        sp.add_argument(
            "--app",
            help='Mac app or browser to control, e.g. Safari, "Google Chrome", Arc, Slack '
            "(default: frontmost app that isn't your terminal)",
        )
        sp.add_argument("--headless", action="store_true", help=argparse.SUPPRESS)

    r = sub.add_parser("run", help="do a task (default)")
    common(r)
    r.add_argument("task", nargs="*")
    m = sub.add_parser("map", help="print the screen map for the current app")
    common(m)
    m.add_argument("--delay", type=float, default=0, help="seconds to wait before reading")
    m.add_argument("--lines", type=int, default=150)
    m.add_argument("--profile", action="store_true", help="show where the read time went")
    b = sub.add_parser("bench", help="blue-squares speed test")
    b.add_argument("--seconds", type=int, default=20)
    b.add_argument("--headless", action="store_true")
    sub.add_parser("stats", help="speed stats from your logs")
    sv = sub.add_parser("serve", help="run the engine for the menu-bar app")
    common(sv)
    md = sub.add_parser("models", help="race planner models on OpenRouter: speed and accuracy")
    md.add_argument("--models", help="comma-separated OpenRouter model ids (default: a list of fast ones)")
    md.add_argument("--runs", type=int, default=3)
    md.add_argument("--reasoning", default="low", help='"low", "minimal", or "" for the model default')

    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in {"run", "map", "bench", "stats", "models", "serve", "-h", "--help", "--version"}:
        argv = ["run", *argv]
    if not argv:
        argv = ["run"]
    args = p.parse_args(argv)
    return {
        "run": cmd_run,
        "map": cmd_map,
        "bench": cmd_bench,
        "stats": cmd_stats,
        "models": cmd_models,
        "serve": cmd_serve,
    }[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
