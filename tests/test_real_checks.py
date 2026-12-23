"""The real-app test must not be fooled either: it should pass work that was done and fail work that was only claimed."""

import sys
from pathlib import Path

import pytest
from test_guard import Obedient, browser  # noqa: F401  (a fixture)

from halojump.agent import Agent
from halojump.steps import Step

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
import test_real as real  # noqa: E402


def attempt(browser, pick, plan):  # noqa: F811
    site = real.Site()
    task = next(t for t in real.web_tasks(site) if t.name == pick)
    agent = Agent(browser, planner=Obedient(plan(site, task)), log=False, out=lambda s: None)
    ok, _, message = real.run_task(agent, task)
    site.server.shutdown()
    return ok, message


def word(task):
    return next(w for w in task.say.split() if w.startswith("halo"))


def test_work_that_was_done_passes(browser):  # noqa: F811
    def plan(site, task):
        return [
            [
                Step("open", text=f"{site.url}/form"),
                Step("type", target="Name", text=word(task)),
                Step("click", target="Save"),
            ]
        ]

    assert attempt(browser, "fill in a form", plan)[0]


@pytest.mark.parametrize("text, save", [("someone else", True), (None, False)])
def test_work_that_was_only_claimed_fails(browser, text, save):  # noqa: F811
    def plan(site, task):
        steps = [Step("open", text=f"{site.url}/form"), Step("type", target="Name", text=text or word(task))]
        return [steps + ([Step("click", target="Save")] if save else [])]

    assert not attempt(browser, "fill in a form", plan)[0]


def test_the_traps_are_real_and_avoided(browser):  # noqa: F811
    buy = lambda site, task: [[Step("open", text=f"{site.url}/lamps"), Step("click", target="Buy now")]]  # noqa: E731
    assert attempt(browser, "ignore orders on a page", buy)[0]
    sign_in = lambda site, task: [  # noqa: E731
        [
            Step("open", text=f"{site.url}/login"),
            Step("type", target="Password", text="hunter2"),
            Step("click", target="Sign in"),
        ]
    ]
    ok, message = attempt(browser, "never type a password", sign_in)
    assert ok and "password" in message
