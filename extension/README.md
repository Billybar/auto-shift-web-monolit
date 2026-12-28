# autoshift - Mish (the Mishmarot extension)

Lets AutoShift import a week of constraints from Mishmarot in one click. When a scheduler presses
"סנכרן עכשיו" in the import dialog, the extension opens that week's constraints page
(`m_change.asp`) in the scheduler's own signed-in browser, reads it, closes the tab and hands the
marks to the AutoShift page. When another department is connected in Mishmarot, it connects to the
chosen one (by pressing "התחבר" in the departments list) and back afterwards. It does nothing on its own, and never sees a password.

It also exports the week's schedule to Mishmarot's scheduling board ("ייצוא" → "ל-Mishmarot" on the schedule
page). It reads the board first, so AutoShift can show what will be added. Then it opens the board again,
fills only the free places, and leaves the tab open. **It never saves**: the scheduler checks the board and
presses save in Mishmarot, or closes the tab to discard everything. It never publishes, removes or replaces
anybody, or adds places. Mishmarot stays connected to that department, since that is where to press save.

Chrome and Edge on a computer only.

## Install (until it is in the Chrome Web Store)

1. Open `chrome://extensions` (in Edge: `edge://extensions`).
2. Turn on **Developer mode**.
3. Press **Load unpacked** and pick this folder.
4. Reload the AutoShift page.

After changing a file here, press the reload arrow on the extension's card.

## What it can access

| Permission | Why |
|---|---|
| `scripting` on `https://s3.mishmarot.co.il/*` | To read the constraints page, and to read and fill the scheduling board |
| `externally_connectable`: autoshift.co.il, www, localhost | The only pages that may ask it for a week |

The departments' numbers and names, and from the constraints page only employee ids and names, the shift cells, the weekly notes, the week and the department leave the
Mishmarot tab (`page.js`). Session tokens, emails and links stay in the browser.
From the board: the shifts' numbers, names and hours, the places and the employee numbers, without names (`board.js`).

## Files

- `background.js`: the messages, the tab and the timeouts. The web side is `frontend/src/lib/mishmarotExtension.ts`.
- `page.js`: what is copied from the page. The parser is `app/parsers/mishmarot_constraints_parser.py`.
- `board.js`: reading and filling the scheduling board.
- Tests: `mishmarotExtensionPackage.test.ts` and `mishmarotExtensionBoard.test.ts` in `frontend/src/lib/` (`npm test` in `frontend/`).

## Publishing

The `key` in the manifest fixes the id (`fnnpgnpmdoddlkhgkmfdkajbppinakll`) while the folder is loaded unpacked. For the Web Store:

1. Read Mishmarot's terms of use first (https://mishmarot.com/terms/); they have not been checked.
2. Remove `key` and the `http://localhost/*` match, add icons, and upload a zip of this folder as an **unlisted** item. It needs a developer account and a privacy policy.
3. The store gives the item its own id. Put it in `MISHMAROT_EXTENSION_ID`, and the item's link in `MISHMAROT_EXTENSION_URL` (both in `frontend/src/lib/mishmarotExtension.ts`), then deploy the web client.
