from pathlib import Path

import miniflux as m

m.HOME = Path("rss-sample/profiles/1")
m.HOME.mkdir(exist_ok=True, parents=True)
titles = [
    "The quiet art of designing for an e-ink screen",
    "How tree rings keep a record of the weather",
    "A field guide to the night sky over the coast",
    "On libraries, memory, and the value of getting lost",
    "What we learned rebuilding a railway timetable",
    "A long walk through a city made for bicycles",
    "Running offline",
    "Designing for the seasons",
]
m.save(
    "latest",
    [
        [
            str(i + 1),
            "read" if i == 2 else "unread",
            str(5 + i) + " min",
            "2026-12-27",
            "Weekend review" if i % 2 else "Field Notes",
            t,
        ]
        for i, t in enumerate(titles)
    ],
)
m.save(
    "feeds",
    [
        [str(i + 61), "read", "-", "-", "Miniflux", name]
        for i, name in enumerate(
            ["Field Notes", "Long Reads", "Weekend Review", "World News"]
        )
    ],
)
