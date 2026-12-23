import plistlib

from halojump import apps


def _app(root, name, bid, schemes=(), ui_element=False):
    d = root / f"{name}.app" / "Contents"
    d.mkdir(parents=True)
    info = {
        "CFBundleName": name,
        "CFBundleIdentifier": bid,
        "CFBundleURLTypes": [{"CFBundleURLSchemes": list(schemes)}],
    }
    if ui_element:
        info["LSUIElement"] = True
    with open(d / "Info.plist", "wb") as f:
        plistlib.dump(info, f, fmt=plistlib.FMT_BINARY)


def test_scan_and_hint(tmp_path):
    root = tmp_path / "Applications"
    root.mkdir()
    _app(root, "Spotify", "com.spotify.client", ["spotify", "https"])
    _app(root, "Notes", "com.apple.Notes")
    _app(root, "Helper", "x.helper", ui_element=True)
    found = apps.scan([root], tmp_path / "cache.json")
    assert [a["name"] for a in found] == ["Notes", "Spotify"]
    assert found[1]["schemes"] == ["spotify"]
    assert apps.scan([root], tmp_path / "cache.json") == found  # from cache
    h = apps.hint("play As It Was by Harry Styles on Spotify", found)
    assert "Spotify is installed" in h and "spotify:" in h and "Notes" in apps.overview(found)
    assert "Notes is installed" not in h


def test_destination_is_only_an_app_you_say_to_work_in():
    all_ = [{"name": n, "file": n, "id": n, "schemes": []} for n in ("Discord", "Music", "Notes", "Spotify")]
    for task, want in (
        ("message riley on discord hi", "Discord"),
        ("open Spotify and play drake", "Spotify"),
        ("put on music", ""),
        ("play music on youtube", ""),
        ("write it in my notes", "Notes"),
        ("copy it from Notes and send it on Discord", ""),
        ("play drake", ""),
    ):
        assert apps.destination(task, all_) == want, task


def test_apps_by_the_names_people_use():
    all_ = [
        {"name": n, "file": f, "id": n, "schemes": []}
        for n, f in (
            ("Google Chrome", "Google Chrome"),
            ("Code", "Visual Studio Code"),
            ("zoom.us", "zoom.us"),
            ("Postman", "Postman"),
            ("Postman Agent", "Postman Agent"),
            ("Disk Utility", "Disk Utility"),
            ("AirPort Utility", "AirPort Utility"),
        )
    ]
    for said, want in (
        ("chrome", "Google Chrome"),
        ("up my chrome", "Google Chrome"),
        ("Chrome app", "Google Chrome"),
        ("visual studio code", "Code"),
        ("zoom", "zoom.us"),
        ("postman", "Postman"),
        ("utility", ""),
        ("netflix", ""),
    ):
        assert apps.find(said, all_) == want, said
    assert apps.destination("can you run a command to open up my chrome", all_) == "Google Chrome"
    assert [a["name"] for a in apps.named("find flights on chrome", all_)] == ["Google Chrome"]
