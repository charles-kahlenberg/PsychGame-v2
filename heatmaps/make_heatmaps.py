"""Draws one click heat map per screen. Clicks were logged by object name, not position,
so each element is shaded as a whole.

Usage: python make_heatmaps.py DATA_DIR
DATA_DIR holds clicks.json, visits.json and sessions.json, each the output of
`wrangler d1 execute psych_log_db --remote --json --command "..."` (from CloudflareWorker/psych-log):
  SELECT session_id s, timestamp t, object_name o FROM click_events
  SELECT session_id s, timestamp t, menu_name m, duration_ms d FROM menu_durations
  SELECT session_id s, test_group g, started_at st FROM sessions

screens/ holds a 1280x720 screenshot per screen and, where there is a .json beside it,
the name the game's own click logger gave each point of a grid over that screenshot.
"""
import collections, datetime as dt, json, os, sys
from PIL import Image, ImageDraw, ImageEnhance, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))


def load(name):
    with open(os.path.join(sys.argv[1], name + ".json"), encoding="utf-8-sig") as f:
        return json.load(f)[0]["results"]


def ts(s):
    return dt.datetime.fromisoformat(s[:23].rstrip("Z") + "+00:00").timestamp()


# ---- which screen each click was on ----
sessions = {s["s"]: s for s in load("sessions")}
visits = collections.defaultdict(list)
for v in load("visits"):
    end = ts(v["t"])
    visits[v["s"]].append((end - v["d"] / 1000, end, v["m"]))

all_clicks = sorted(load("clicks"), key=lambda c: c["t"])
clicks = [c for c in all_clicks if sessions[c["s"]]["g"] in (2, 3)]
for c in clicks:
    t = ts(c["t"])
    c["screen"] = next((m for a, e, m in sorted(visits[c["s"]]) if a - .05 <= t <= e + .05), None)
    c["o"] = c["o"] or "(nothing)"

# The username pop-up sits over the main menu, and its Continue button has the same
# name as Load Game. It's a session's first ContinueButton click, made as the session
# starts and before any other menu button; everything up to it belongs to the pop-up.
PROMPT_ONLY = {"Text", "Placeholder", "UsernameInputField", "Label", "Panel", "Flash", "OkButton"}
by_session = collections.defaultdict(list)
for c in clicks:
    if c["screen"] == "main_menu":
        by_session[c["s"]].append(c)
for sid, cs in by_session.items():
    first = next((c for c in cs if c["o"] in ("ContinueButton", "NewGameButton", "Credits", "ResetGame", "Rules")), None)
    dismissed = None
    if first and first["o"] == "ContinueButton" and ts(first["t"]) - ts(sessions[sid]["st"]) < 5:
        dismissed = first["t"]
    for c in cs:
        if c["o"] in PROMPT_ONLY or (dismissed and c["t"] <= dismissed):
            c["screen"] = "sign_in"

counts = collections.defaultdict(collections.Counter)
for c in clicks:
    counts[c["screen"]][c["o"]] += 1


# ---- what to draw ----
def grid(screen):
    """name -> list of grid cells (x0, y0, x1, y1) the logger gave that name."""
    with open(os.path.join(HERE, "screens", screen + ".json")) as f:
        g = json.load(f)
    half, cells = g["step"] / 2, collections.defaultdict(list)
    for (x, y), n in zip(g["pts"], g["names"]):
        cells[n or "(nothing)"].append((x - half, y - half, x + half, y + half))
    return cells


# Each element: (label, logged names, areas). An area is a list of rectangles; a count
# shared by several areas (the five Hint buttons) is split evenly between them.
def cells(screen, label, *names):
    g = grid(screen)
    return label, names, [[r for n in names for r in g[n]]]


def box(label, rect, *names):
    return label, names, [[rect]]


def split(screen, name):
    """Separate the cells of one name into its touching groups."""
    left, step, groups = set(grid(screen)[name]), 16, []
    while left:
        group = [left.pop()]
        for x0, y0, x1, y1 in group:  # grows while we walk it
            for dx, dy in ((step, 0), (-step, 0), (0, step), (0, -step)):
                n = (x0 + dx, y0 + dy, x1 + dx, y1 + dy)
                if n in left:
                    left.remove(n)
                    group.append(n)
        groups.append(group)
    return sorted(groups, key=min)


outside_book = [(0, 0, 1280, 90), (0, 668, 1280, 720), (0, 90, 170, 668), (1126, 90, 1280, 668)]

# screen file, title, click screen, elements, note
MAPS = [
    ("prompt", "Username pop-up (first thing shown)", "sign_in", [
        box("Username box", (520, 347, 760, 376), "Text", "Placeholder", "UsernameInputField"),
        box("Continue", (580, 391, 700, 423), "ContinueButton"),
    ], ""),
    ("menu", "Main menu", "main_menu", [
        cells("menu", "Load Game", "ContinueButton"),
        cells("menu", "New Game", "NewGameButton"),
        cells("menu", "Reset Saves", "ResetGame"),
        cells("menu", "Rules", "Rules"),
        cells("menu", "Credits", "Credits"),
    ], ""),
    ("intro", "Scenario intro", "introduction", [
        cells("intro", "Speech bubble", "SpeechBubble"),
        cells("intro", "Continue", "Continue"),
        cells("intro", "Brainy", "NPC"),
    ], "Bubble text in the screenshot is a placeholder."),
    ("respond", "Scenario response", "respond", [
        cells("respond", "Scenario text", "Bubble Box"),
        cells("respond", "Response box", "Text", "ResponseInput", "Placeholder"),
        box("Scrollbar", (888, 280, 902, 414), "Handle", "Scrollbar"),
        cells("respond", "Brainy", "Brain"),
        cells("respond", "Submit", "SubmitButton"),
        *[cells("respond", f"Card {i}", f"Card{i}") for i in range(1, 6)],
        ("Hint, each", ("HintButton",), split("respond", "HintButton")),
        cells("respond", "Dictionary", "DictionaryButton"),
        cells("respond", "Refresh", "RefreshCardsButton"),
        cells("respond", "Menu", "BackButton"),
    ], "Which card's Hint button was clicked wasn't recorded, so its total is split evenly over the five."),
    ("hint", "Scenario response, Brainy's hint open", "respond", [
        box("Hint bubble", (379, 268, 906, 426), "HintBubbleContainer"),
    ], "Percentages are of all clicks on the response screen."),
    ("dictionary", "Scenario response, dictionary open", "respond", [
        ("Outside the book (closes it)", ("DictionaryOverlay",), [outside_book]),
        cells("dictionary", "Term list", "Index"),
        cells("dictionary", "Blank page", "DictionaryPage"),
        cells("dictionary", "Term title", "Title"),
        cells("dictionary", "Definition", "Definition"),
    ], "Percentages are of all clicks on the response screen."),
    ("grading", "Grading", "grading", [
        cells("grading", "Show Scenario", "ScenarioTab"),
        cells("grading", "Show Your Response", "YourResponseTab"),
        cells("grading", "Feedback", "AIResponseScrollViewPanel"),
        cells("grading", "Score", "Image"),
        cells("grading", "Brainy", "Brainy"),
        cells("grading", "Next", "NextButton"),
    ], "Feedback text in the screenshot is a placeholder."),
    ("credits", "Credits", "credits", [
        box("Menu", (30, 643, 183, 692), "MenuButton"),
    ], "The list scrolls, so clicks on a name in it (Horse) have no fixed spot."),
]

# Names that mean "no particular thing", in plain words for the footer.
PLAIN = {"Canvas": "empty space", "Background": "empty space", "(nothing)": "empty space",
         "TransitionClickBlocker": "during a transition", "Flash": "during the opening animation",
         "Label": "pop-up heading", "Panel": "pop-up background", "OkButton": "slow-graphics notice's OK",
         "Review": "Review button (older version)", "Horse": "a name further down the list",
         "No": "a 'No' button", "Card": "a card (number not recorded)"}

# Text and pictures that don't catch clicks are logged as whatever is behind them.
PLAIN_ON = {"introduction": {"Background": "background or the scenario picture (not told apart)"},
            "credits": {"Canvas": "background or the names on it (not told apart)"}}


# ---- drawing ----
def heat(v):
    """0..1 -> blue, cyan, yellow, orange, red."""
    stops = [(40, 90, 230), (0, 200, 220), (250, 225, 40), (250, 130, 20), (220, 20, 20)]
    i = min(int(v * 4), 3)
    f = v * 4 - i
    return tuple(round(a + (b - a) * f) for a, b in zip(stops[i], stops[i + 1]))


def font(size):
    return ImageFont.truetype("arialbd.ttf", size)


# One colour scale per click screen, so the three response-screen images compare.
hottest = collections.defaultdict(int)
for _, _, screen, elements, _ in MAPS:
    for _, names, areas in elements:
        hottest[screen] = max(hottest[screen], sum(counts[screen][n] for n in names) / len(areas))

drawn = collections.defaultdict(set)
for _, _, screen, elements, _ in MAPS:
    for _, names, _ in elements:
        drawn[screen] |= set(names)

for file, title, screen, elements, note in MAPS:
    total = sum(counts[screen].values())
    shot = Image.open(os.path.join(HERE, "screens", file + ".png")).convert("RGB")
    shot = ImageEnhance.Brightness(ImageEnhance.Color(shot).enhance(0)).enhance(.55).convert("RGBA")
    layer = Image.new("RGBA", shot.size)
    paint = ImageDraw.Draw(layer)
    labels = []
    # biggest areas first, so small ones aren't painted over
    for label, names, areas in sorted(elements, key=lambda e: -len(e[2][0])):
        n = sum(counts[screen][x] for x in names)
        for area in areas:
            each = n / len(areas)
            if each:
                color = heat((each / hottest[screen]) ** .5) + (170,)
                for x0, y0, x1, y1 in area:
                    paint.rectangle((x0, y0, x1 - 1, y1 - 1), fill=color)
            cx = (min(r[0] for r in area) + max(r[2] for r in area)) / 2
            cy = (min(r[1] for r in area) + max(r[3] for r in area)) / 2
            if area is outside_book:
                cx, cy = 640, 45
            if label == "Scrollbar":
                cx, cy = 975, 300
            about = "≈" if len(areas) > 1 else ""
            labels.append((cx, cy, f"{label}\n{about}{each:,.0f}  ({each / total:.1%})"))
    shot = Image.alpha_composite(shot, layer)
    d = ImageDraw.Draw(shot)
    for cx, cy, text in labels:
        x0, y0, x1, y1 = d.multiline_textbbox((cx, cy), text, font=font(13), anchor="mm", align="center")
        dx = max(4 - x0, 0) + min(1276 - x1, 0)
        d.rounded_rectangle((x0 - 4 + dx, y0 - 3, x1 + 4 + dx, y1 + 3), 5, fill=(0, 0, 0, 215))
        d.multiline_text((cx + dx, cy), text, font=font(13), fill="white", anchor="mm", align="center")

    # what isn't on the picture; response-screen states list only the main image's leftovers
    rest = collections.Counter()
    for name, n in counts[screen].items():
        if name not in drawn[screen]:
            rest[PLAIN_ON.get(screen, {}).get(name, PLAIN.get(name, name))] += n
    footer = [note] if note else []
    if file == "respond":
        footer.append("Clicks on Brainy's hint bubble and on the open dictionary are on images 5 and 6.")
    if file not in ("hint", "dictionary") and rest:
        items = [f"{k} {v:,} ({v / total:.1%})" for k, v in rest.most_common()]
        line = "Not on the picture:"
        for item in items:
            if len(line) + len(item) > 140:
                footer.append(line)
                line = "   "
            line += " " + item + ";"
        footer.append(line.rstrip(";"))

    out = Image.new("RGB", (1280, 720 + 64 + 24 * len(footer) + 12), (20, 20, 24))
    out.paste(shot.convert("RGB"), (0, 64))
    d = ImageDraw.Draw(out)
    d.text((16, 14), title, font=font(24), fill="white")
    d.text((16, 44), f"{total:,} clicks on this screen · test groups 2 and 3 · shaded per element, not by exact position",
           font=font(13), fill=(190, 190, 200))
    for i in range(240):
        d.line((1024 + i, 22, 1024 + i, 36), fill=heat(i / 239))
    d.text((1016, 30), "fewer", font=font(12), fill="white", anchor="rm")
    d.text((1264, 44), "more clicks", font=font(12), fill="white", anchor="ra")
    for i, line in enumerate(footer):
        d.text((16, 792 + 24 * i), line, font=font(13), fill=(190, 190, 200))
    number = [m[0] for m in MAPS].index(file) + 1
    out.save(os.path.join(HERE, f"{number}_{file}.png"))

# ---- every click must be accounted for ----
assert sum(sum(c.values()) for c in counts.values()) == len(clicks)
for screen, names in drawn.items():
    listed = [n for _, ns, _ in [e for m in MAPS if m[2] == screen for e in m[3]] for n in ns]
    assert len(listed) == len(set(listed)), f"{screen}: a name is drawn twice"
print("all clicks", len(all_clicks), "| other groups", len(all_clicks) - len(clicks))
for screen, c in sorted(counts.items(), key=lambda x: -sum(x[1].values())):
    on = sum(v for k, v in c.items() if k in drawn.get(screen, ()))
    print(f"{screen}: {sum(c.values())} clicks, {on} drawn, not drawn: {dict((k, v) for k, v in c.items() if k not in drawn.get(screen, ()))}")
