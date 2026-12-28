from pathlib import Path

import rss

rss.HOME = Path("rss-sample")
rss.HOME.mkdir(exist_ok=True)
names = [
    "The quiet art of designing for an e-ink screen",
    "How tree rings keep a record of the weather",
    "A field guide to the night sky over the coast",
    "On libraries, memory, and the value of getting lost",
    "What we learned rebuilding a railway timetable",
    "A long walk through a city made for bicycles",
    "On reading slowly",
]
feeds = {}
for i, source in enumerate(["Field Notes", "Weekend Review"]):
    url = "https://" + ["field.example", "weekend.example"][i] + "/feed"
    entries = {
        str(n + 1): {
            "title": names[n],
            "date": "2026-12-" + str(28 - n),
            "read": n == 2,
            "minutes": n + 3,
        }
        for n in range(i, 7, 2)
    }
    feeds[rss.ident(url)] = {"url": url, "title": source, "entries": entries}
rss.save(feeds)
(rss.HOME / "active").write_text("1")
Path("accounts/1").mkdir(exist_ok=True, parents=True)
Path("accounts/1/label").write_text("Miniflux")
profile = Path("accounts/2")
profile.mkdir(parents=True, exist_ok=True)
(profile / "label").write_text("Weekend reading")
