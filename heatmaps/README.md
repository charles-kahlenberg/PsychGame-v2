# Click heat maps

Test groups 2 and 3, 2026-10-21 to 2026-12-07. Regenerate with `make_heatmaps.py` (usage at its top).

**Read them as "which thing was clicked", not "where".** The game logged the name of the clicked
object and no screen position, so each element is shaded evenly. Colour compares elements within
one screen (the three response-screen images share one scale). Layout is shown at 16:9 (1280x720).

Assumptions:
- Each click is put on the screen the player was on at that time.
- The five Hint buttons share one name; their total is split evenly.
- `Handle` / `Scrollbar` clicks are drawn on the response box's scrollbar. The scenario box could
  also scroll in a small window, and its clicks would carry the same name.
- The username pop-up's Continue shares a name with Load Game; they are separated by timing.

Not mapped:

| Screen | Clicks |
|---|---|
| Game end | 25 (16 empty space, 9 Back) |
| Rules | 4 (2 empty space, 2 Return) |
| Save select | 1 (Back) |
| Loading, review | 0 |
| No screen matched | 273 |
| Group 1 (one session) | 2 |

Transitions were not logged as screens. Clicks during one are listed under the screen they happened on.
