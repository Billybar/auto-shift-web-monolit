# CLAUDE.md

AutoShift is a shift-scheduling SaaS (autoshift.co.il). This repo is a monorepo with:
- a FastAPI backend in `app/`, entry point `main.py`
- a React web client in `frontend/`
- an Expo mobile client in `mobile/`
- a Chrome/Edge extension in `extension/` that reads Mishmarot's constraints page and fills its scheduling board (see "Mishmarot sync" and "Mishmarot export" below)

The backend uses a CP-SAT solver to generate weekly schedules from employee constraints, per-location demand, and optimization weights.

> Before working in `mobile/`, read [mobile/CLAUDE.md](mobile/CLAUDE.md). Expo v58 APIs differ from older versions, so use the versioned docs.

## Tech Stack

**Backend**
- Python 3.10, FastAPI, and Uvicorn
- SQLAlchemy 2.x in typed style (`Mapped[...]`, `mapped_column`, `select()`)
- Pydantic v2 (`ConfigDict(from_attributes=True)`)
- Alembic migrations, PostgreSQL 15 through `psycopg2-binary`
- Google OR-Tools CP-SAT for the scheduling engine
- Auth: PyJWT, and passlib + bcrypt (`bcrypt==4.0.1` is pinned deliberately for passlib compatibility)
- BeautifulSoup parses constraint exports from the external systems Yalam and Mishmarot
- httpx talks to Yalam's web API for the constraints sync; `cryptography` (Fernet) encrypts the saved Yalam passwords
- Password-reset OTP emails go out over SMTP

**Web (`frontend/`)**
- React 19, TypeScript 5.9, Vite 7
- Tailwind CSS 3 and shadcn/radix-ui
- axios, TanStack Query 5, react-router-dom 7, sonner (toasts), lucide-react, jwt-decode
- Vitest + Testing Library

**Mobile (`mobile/`)**
- Expo 58 / React Native 0.88, expo-router (file-based routes in `src/app/`)
- NativeWind
- EAS builds (`eas.json`)

**Infra**
- `Dockerfile` has two stages: Node 20 builds `frontend/` with `vite build` only (the production server lacks the memory for `tsc -b`, so run `npm run typecheck` locally before deploying), then the Python 3.10 image copies `dist/` into `/app/static` and runs `python main.py`. FastAPI serves the SPA.
- `docker-compose.yml` runs the `auto-shift` app (`${HOST_PORT}:8000`) and `db` (postgres:15 on a `postgres_data` named volume, published on `127.0.0.1:5432` only: Docker-published ports skip the firewall). Settings come from `.env`.
- `docker-compose.override.yml` (gitignored, local only) bind-mounts the source for local development and sets `UVICORN_RELOAD=true`. `python main.py` reloads only with that setting, so production runs a single process.
- `docker-compose.test.yml` runs an isolated `db_test` with a healthcheck, plus a `sut` service that runs `pytest`.
- `docker-compose.demo.yml` runs the public demo next to production: the same image with its own disposable DB. See "Demo instance" below.
- `docker-compose.e2e-db.yml` (project `autoshift-e2e`, `127.0.0.1:5434`) is the throwaway Postgres of the Playwright tests; `frontend/e2e/backend.mjs` starts it and the run's teardown stops it.
- `docker-compose.migration-check-db.yml` (project `autoshift-migcheck`, `127.0.0.1:5435`, postgres:15 like production) is the throwaway Postgres of `scripts/check_migrations.py`, which starts and stops it.
- The root `package.json` is a leftover. The real web dependencies are in `frontend/package.json`.

## Commands

```bash
# Full stack
docker-compose up --build

# Backend, local (needs DATABASE_URL in .env)
pip install -r requirements.txt
alembic upgrade head                # existing DB only; an empty DB is built by the app on startup (see Coding Rule 5)
uvicorn main:app --reload           # Swagger at http://localhost:8000/docs

# Migrations
alembic revision --autogenerate -m "describe change"
python scripts/check_migrations.py  # before deploying a migration: production's schema → upgrade, downgrade, upgrade (see Coding Rule 5). Uses .venv and Docker; --dump PATH, --strict (drift fails too), --keep

# The check's dump: on the server, from the app folder. Schema and the alembic_version row only, no data.
# Copy it to migration-check/prod-schema.sql (gitignored) with scp, then delete it on the server. Run `docker pull postgres:15` locally first.
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --schema-only --no-owner --no-privileges' > prod-schema.sql
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --data-only -t alembic_version' >> prod-schema.sql

# Tests (isolated Postgres)
docker-compose -f docker-compose.test.yml up --build --abort-on-container-exit
pytest                              # locally, if DATABASE_URL points to a disposable test DB

# Demo instance (on the server, only when you choose; wipes the demo DB)
bash deploy-demo.sh

# Web client
cd frontend && npm install && npm run dev   # also: npm run build / npm run lint / npm run typecheck / npm test / npm run test:coverage
npm run e2e                                 # in frontend/: Playwright end-to-end tests; needs Docker and the repo's .venv (once: npx playwright install chromium)
```

### Debugging (VS Code, `.vscode/launch.json`)
| Mode | How | Notes |
|---|---|---|
| Docker | `docker compose up --build` | No debugger. Same as production |
| Local debug | F5 → "Backend: local debug" (or the "Full stack: local debug" compound, which adds Edge + Vite on :5173) | The task stops the app container and starts only `db`. Reads `.env.debug`: a gitignored copy of `.env` whose DB host is `localhost`, because `db` resolves only inside Docker. Uses `.venv` |
| Attach to container | `docker compose -f docker-compose.yml -f docker-compose.override.yml -f docker-compose.debug.yml up`, then F5 → "Backend: attach to container" | debugpy on `127.0.0.1:5678`. Never use `docker-compose.debug.yml` in production |

- uvicorn runs without `--reload` under the debugger, because breakpoints don't bind in the reloader's child process. Restart with Ctrl+Shift+F5.
- "Pytest: current file" uses a throwaway Postgres from `docker-compose.pytest-db.yml` on :5433. Never point tests at the dev DB: the fixtures drop all tables.

## Architecture

### Backend layers
| Path | Responsibility |
|---|---|
| `main.py` | App setup, lifespan, CORS, router registration under `/api/<resource>`, SPA catch-all (must stay the **last** route) |
| `app/api/endpoints_<resource>.py` | One `APIRouter` per resource. Handlers stay thin: validation, RBAC, DB access |
| `app/api/dependencies.py` | JWT decoding and role guards: `get_current_user`, `get_current_scheduler_user`, `get_current_manager_user`, `get_current_admin_user` |
| `app/api/access.py` | `AccessScope` and `ensure_location_access`: which locations and clients a user can reach |
| `app/core/models.py` | SQLAlchemy ORM models |
| `app/core/schemas.py` | Pydantic schemas named `XBase` / `XCreate` / `XUpdate` / `XResponse` |
| `app/core/enums.py` | `str` enums (`RoleEnum`, `ConstraintType`, `ConstraintSource`, `ShiftCategory`, `ErrorCode`) with lowercase values |
| `app/core/shift_timing.py` | Pure functions from shift hours to category, rest rules and long-shift covers, shared by the engine, the services and the API |
| `app/core/errors.py` | `AppError` and its handler: failures a user can act on become `{"detail", "code", "params"}` responses |
| `app/core/database.py` | Engine, `SessionLocal`, the `get_db` dependency |
| `app/core/security.py`, `config.py` | Password hashing, JWT creation, env-based settings |
| `app/services/` | Multi-step business logic as plain functions: `weekly_schedule_service` (DB → solver → DB), `employee_service` (an employee with their login), `constraints_import_service`, `constraints_sync_service` (a week straight from Yalam with the scheduler's saved login; its `yalam_session` is the one way to a signed-in `YalamClient`; see "Yalam sign-in" below), `schedule_export_service` (a week's saved schedule into Yalam's work arrangement: adds and updates only, through the location's `YalamPostLink`s from Yalam posts to shifts. A location may span several Yalam units: its one saved unit (`Location.yalam_*`) is picked in both the constraints sync and the export dialog, and the manager runs each per unit. Post ids are unique across units, so the links of every unit live together; `linked_posts` in the result tells the web dialog to open the links step for a unit with none), `auth_service` (OTP and email). Services flush; the endpoint commits once |
| `app/engine/` | `ShiftOptimizer` (CP-SAT model), `ConstraintManager` (hard and soft constraints, penalty objective), `EmployeeHistoricalState` (carryover from the previous week), typed inputs in `inputs.py` (`WeeklyConstraintInput`) |
| `app/parsers/` | HTML parsers for Yalam and Mishmarot constraint exports, and `parse_yalam_json` for the sync. Mishmarot has two pages: the constraints page (`mishmarot_constraints_parser`, preferred) and the older schedule page (`mishmarot_parser`) |
| `app/integrations/` | Clients of external systems' web APIs (`yalam_client`: login and its SMS code, units, a week's constraints and absences, and a week's work arrangement with its writes `CheckExceptions` / `UpdateShift`). They raise `AppError` (`EXTERNAL_*`) and never log passwords, codes, tokens or cookies. A service ends its read transaction before calling one, so no DB connection waits on the external system |

### Domain model
`Organization → Client → Location → { Employee (+ EmployeeSettings, EmployeeDefaultConstraint, EmployeeDefaultLongShift), ShiftDefinition → ShiftDemand, Assignment, ScheduleCopy, WeeklyConstraint, WeeklyLongShift, WeeklyNote, LocationWeights, LocationRules }`

- `User` has one role: admin, manager, scheduler, or employee. It can be linked to an `Employee`, and to `Client`s and `Location`s through the `user_clients` and `user_locations` M2M tables. These links define the user's data scope.
- Role hierarchy: admin ⊃ manager ⊃ scheduler ⊃ employee.
- `ShiftDemand.day_of_week` uses 0 = Sunday … 6 = Saturday (Israeli week).
- An employee holds roles (`Position`) through `EmployeePosition`, each with a `rank` (`PositionRank`): at most one `primary`, `secondary` (the default for a role added to an employee), and `other` (the least wanted). Auto-assign prefers the primary: a shift in a secondary role costs `LocationWeights.secondary_position`, one in a role ranked other `other_position`, and an employee without an active primary pays neither. Smart Sync breaks ties between open roles by rank too.
  - Those flat costs add up to the same total whoever takes the shifts outside the primary, so the soft `LocationWeights.position_fairness` (default 2, on everywhere) splits them: among the employees with an active primary, another active role and a settings row, in proportion to their weekly target, over the previous week and this one. Every role but the primary counts 1. The k-th such shift this week costs weight × `POSITION_FAIRNESS_SCALE` (10) × (their shifts outside the primary last week + k − 1) / (their shifts last week + their target), rounded. The − 1 makes the first one free for an employee who had none last week, so the rule spreads those shifts without adding to `secondary_position`'s push back into the primary role (`position_fairness_step_costs` in `app/engine/coverage.py`; last week's roles are `EmployeeHistoricalState.last_week_positions`, read with today's primary). The target, not the shifts actually worked, keeps the model linear, so the split is only roughly proportional. Keep weight × 10 below 2 × `target_shifts`, so it changes which role a shift is in, not how many shifts anyone gets.
- A location can have any number of shifts. The engine reads each shift by its hours only, never by its name or its place in the list (`app/core/shift_timing.py`):
  - The work day runs 04:00 → 04:00, so a shift that starts before 04:00 is the night after its day.
  - The category comes from the start time: morning from 04:00, evening from 12:00, night from 21:00.
  - Less than 8 hours of rest between two shifts is forbidden; 8 to 10 hours is penalized with the `rest_gap` weight. The carryover from the previous week uses the same rules, by each card's own hours when they were edited.
  - An employee works one shift per work day, unless their `EmployeeSettings.double_shift_pref` allows 2 (e.g. morning + night). The 2 must still be `MIN_REST` apart (`RestRules.same_day_hard` / `same_day_soft`). A short rest between them pays the location's `rest_gap` at `normal` (not scaled by `rest_gap_pref`) and nothing at `dont_care`. It is also a link of a `two_rest_gaps` chain, fined by the employee's `two_rest_gaps_pref`. The default, `not_allowed`, keeps one shift a day, and the schedule checker reports `two_shifts_same_day` only above the employee's limit.
  - At most `MAX_WORK_STREAK` (6) work days in a row. By default the streak at the end of the previous week counts (`EmployeeHistoricalState.history_streak`); a location whose `LocationRules.work_streak_scope` is `week` counts only the scheduled week, so up to 12 days in a row can happen across two weeks. The rest rules always count the previous week.
  - A location whose `LocationRules.limit_weekend_streak` is on allows at most `MAX_WEEKEND_STREAK` (3) weekends in a row. Weekend shifts are Friday evening / night and Saturday morning / evening, by the shift's hours and work day (`shift_timing.is_weekend_shift`; Friday morning and Saturday night are not), and one of them makes a worked weekend. The previous weekends count (`EmployeeHistoricalState.weekend_streak`, read from the 3 weeks before). A `must_work` mark on weekend shifts wins over the rule for those shifts only (see "must_work marks win" below). When the weekend the rule takes away is what a weekly minimum needed, the minimum's slack covers it (see "Weekly minimum" below).
  - The same weekend shifts pay more, so the soft `LocationWeights.weekend_fairness` (default 2, on everywhere) splits them evenly: an employee's k-th weekend shift of the week costs weight × (their weekend shifts in the previous `WEEKEND_FAIRNESS_WEEKS` (4) weeks + k), so the cheapest split is the most even one (`EmployeeHistoricalState.weekend_shifts`, from `_weekend_history`). `EmployeeSettings.weekend_pref` scales it on its own scale (`WEEKEND_PREFERENCE_MULTIPLIER`: `not_interested` ×3, `normal` ×1, `very_interested` ×0, free).
  - Weekly minimum (`EmployeeSettings.min_shifts_per_week`) is a last resort, never a cause of an infeasible week: it always has slack, and phase 1 of the solve minimizes `ConstraintManager.relaxation_cost()` before the unfilled slots (phase 2 keeps it). So a minimum is lowered only when the rules, the marks and the other employees leave no way to meet it, by the smallest total, then spread evenly (the k-th missed shift of one employee costs k more). Each cut comes back as `min_shifts_lowered`; if phase 1 hit its time limit before proving the cut minimal, `min_shifts_cut_unproven` too. The schedule check compares against the requested minimum and reports a shortfall under `warnings`, not `violations`.
  - **`must_work` marks win over the hard rules**: a scheduler who marks a shift as a must means it. Rest (in the week, between 2 shifts of one day, after last week), the daily limit, `max_shifts_per_week`, the work streak and the weekend streak give way, and a shift with more marked people than its demand is staffed above it. A rule gives way only where the marks alone break it: every shift worked in the break is a mark cell (`mark_cells` in `constraints_manager.py`, over the shifts the employee can fill; a frozen card on a mark cell counts as one). Each such spot gets a break variable (`ConstraintManager.rule_breaks`, `CoverageModel.overstaff`), and `relaxation_cost` ranks them: missed marks (freeze only) above breaks, breaks above weekly minimums. So the fewest rules break, a minimum is never kept by breaking a rule, and a week without clashing marks gets no new variable. Without a freeze nothing can make a week infeasible any more: one shift per mark and nothing else is always a solution, so `failure_reason: 'infeasible'` is only a guard and only the time limit fails a run. The draft reports the breaks in `rule_breaks` (the schedule check run on it, tagged violations only) and each overstaffed slot as `must_work_over_demand`. The check keeps them as violations with `by_must_work: true` (the web adds "(לפי אילוץ "חייב")"), with the same conditions as the engine, so every violation of a draft without a freeze is tagged; the service logs an untagged one as a bug.
  - An employee can mark a constraints-board row on a date as one they can work long, 12 hours (`WeeklyLongShift`, and `EmployeeDefaultLongShift` in the default week). It is **consent only**: neither a wish nor a limit, set per row and day beside the cell's `WeeklyConstraint` (so a cell can be both "prefer to" and long), never on a "cannot work" cell. The scheduler uses it by editing a card's hours by hand, or by letting one auto-assign run use it (below); the schedule check and the exports ignore it. The Yalam sync replaces the week's marks with Yalam's ("יכול משמרת ארוכה", `requestType` 3), none included; the HTML and Mishmarot imports can't see such marks and keep the saved ones.
  - **Auto-assign with long shifts** (`use_long_shifts` on `auto-generate`, the "השלמה במשמרות ארוכות" checkbox; off by default, never saved): where a slot would stay empty, two employees who agreed cover it from the shifts around it, e.g. a long morning (07:00–19:00) and a long night (19:00–07:00) for the evening. Always a full pair, both in the slot's role, each in their own shift, and one slot per card. `shift_timing.long_covers` finds the triples by hours only: the handover is 12 hours before the last shift's end, and shifts may overlap by up to 60 minutes. The model is in `app/engine/long_shifts.py`; phase 1 minimizes the long cards last, after the empty slots, so nobody is made long when there are enough people. The cards come back with their hours and the slots in `long_covers`, not in `unfilled_slots`. Long hours give way to the `MIN_REST` around them. A long card counts as one shift in every limit and fairness rule, and the soft `rest_gap` still reads the shift's own hours.
  - **A covered slot** is worked out from the board each time, never stored: two cards of one day and role whose edited hours reach into the shift between them and leave no gap. The rule exists twice and must stay the same: `frozen_covers` (`app/engine/long_shifts.py`, for frozen cards, with the option on or off) and `frontend/src/features/schedule/hooks/longShiftCover.ts` (the violet "מכוסה" cell). The demand doesn't change, so a `must_work` mark on a covered shift is still kept.
  - Constraint imports map their morning / evening / night slot to every shift of that category.
  - The shift list's display order (board, demand template, settings) is `ShiftDefinition.sort_order`, which a scheduler sets from the board, then the hours. Every shift starts at 0, so a location that never reordered gets the time order. The engine and the constraints-board rows ignore it. The board's look of a shift is set from the same menu and saved on it too: `divider_below` (the line under it: `auto` / `none` / `medium` / `thick`; `auto` is thick when the next shift's hours differ) and `color` (background hex, null for none). Both are display only; the engine ignores them.

### Key patterns
- **Smart Sync for assignments**: the client sends the *desired final state* for a date range. The server diffs it against the DB and applies the inserts and deletes in a single transaction. See the module docstring in `app/api/endpoints_assignments.py`. Use the same pattern for other bulk-edit screens.
- **Default constraints** (`app/services/default_constraints_service.py`): `EmployeeDefaultConstraint` is an employee's recurring default week (board row × day of week). An (employee, week) uses the defaults only when (1) no `WeeklyNote` of that week has `submitted_at`, (2) the employee has no `WeeklyConstraint` row in that week, and (3) the week hasn't ended. Saving (`/sync`), importing and publishing (`freeze_week` copies the defaults into rows) mark the week submitted. Read availability only through `effective_constraints`, which the board, the solver and the schedule checker share; a new writer of `WeeklyConstraint` rows should call `mark_submitted`. Long-shift marks follow the same rule: read them only through `effective_long_shifts`, and a writer that decides a week without saying what its long shifts are (publishing, an HTML or Mishmarot import, a client that leaves `long_shifts` out) calls `keep_default_long_shifts` first, or the default ones are lost.
- **Freeze before auto-assign**: the scheduler can freeze rows, days, employees and single cards and re-run the engine on the rest. The freeze lives only in the web page and travels with the request (`AutoScheduleFreeze`, the optional body of `POST /api/assignments/auto-generate/{location_id}`, with the whole board); nothing is saved. The engine reads it as `FreezeInput`: frozen cards are fixed and frozen empty slots stay empty; a single frozen card leaves the rest of its cell open. Frozen cards keep their edited hours: the rest rules around them read those hours, and two long ones can cover a slot. A frozen card may break a hard rule, so each rule is relaxed for frozen cards only, and `must_work` gets slack (the weekly minimum always has it): a run with a freeze must never be infeasible, and a new hard rule has to keep that. A missed mark costs more than any rule broken for the marks, so a mark is missed only when the frozen parts leave no way to keep it (`must_work_frozen`). Don't freeze by writing `must_work` marks: they mean "one of the row's shifts", overwrite the employee's own marks and mark their week as submitted.
- **Location rules** (`LocationRules`, `/api/locations/{id}/rules`): a location's hard scheduling rules, one row per location, beside the soft `LocationWeights`. The web edits them in site settings ("כללי שיבוץ" tab) and in a modal on the schedule page (so the board's unsaved draft stays); both use `useLocationRules` and `LocationRulesForm`. `_load_week_inputs` turns the row into `LocationRulesInput` (`app/engine/inputs.py`), and the solver and the schedule checker get the same instance: if they disagree, the check flags what auto-assign produced. To add a rule:
  1. A column on `LocationRules` whose default (and `server_default`) is the engine's behaviour before the rule, plus a hand-written Alembic migration that backfills existing rows. A missing row means every default.
  2. The field in `LocationRulesBase`, in `LocationRulesInput`, and in `_location_rules` (the service).
  3. The rule in `ConstraintManager`, keeping the freeze contract (relaxed for frozen cards, never infeasible) and giving way to `must_work` marks (a break variable from `_new_break` where every shift involved is a mark cell), and the same rule in `check_schedule` with its violation, tagged `by_must_work` under the same condition.
  4. One more `FormField` in `LocationRulesForm`, the field in the web `LocationRules` type, and the violation's message in `useScheduleCheck`.
  A rule that needs more than the 7 days of history (e.g. "N Saturdays in a row") also adds a field to `EmployeeHistoricalState` and widens `calculate_historical_states`.
- **Yalam sign-in** (`constraints_sync_service`, shared by the constraints sync and the schedule export): Yalam texts a code to the user's phone at every sign-in, so each one costs the scheduler an SMS.
  - `save_account` (a new login) or `send_code` (the saved one) signs in and has Yalam send the text; `finish_sign_in` checks the code and saves a new login only then. The waiting sign-in lives 5 minutes and takes 5 codes. Every password sign-in counts against a per-user limit.
  - The signed-in session is reused until Yalam ends it (a 401), 12 hours at most. It and the waiting sign-in are in memory only, so a deploy or restart means a new code. Don't drop the session on other errors, and never overwrite it from a call that started before a newer sign-in (`_replace_session`).
  - `yalam_session` without a usable session raises `EXTERNAL_CODE_REQUIRED` and never sends a text, because the web lists the units whenever a dialog opens. On the web both dialogs then show `src/components/yalam/YalamCodeForm.tsx`, refetch what failed, and never re-run a sync or an export by themselves.
- **Mishmarot sync**: Mishmarot's bot protection blocks a server-side client, so there is no `MishmarotClient`; don't build one. The browser extension in `extension/` (Manifest V3, plain JS, no build) works in the scheduler's own signed-in browser:
  - A management login ("ניהול על") has no constraints page until a department is connected. The scheduler picks one per location (from `list_departments`; the list and the choice live in `localStorage`, not the DB), and the extension connects to it by pressing "התחבר" on `a_dep.asp`, checks the page's `depId`, and connects back to the previous one. The connected department belongs to the whole Mishmarot session, so never leave it switched silently.
  - The web page sends `{ type: 'read_week', weekStart: <Sunday>, departmentId? }` through `frontend/src/lib/mishmarotExtension.ts`, the only module that touches `chrome`. The extension opens `m_change.asp?...&ss=M/D/YYYY` in a background tab and answers `{ ok: true, html }` or `{ ok: false, code }`. The HTML then goes through the regular `/api/constraints/import-html`.
  - `extension/page.js` builds a new page from a list of known parts, because the real one holds session tokens and emails. When the parser needs another part of the page, add it there too, and raise the manifest's version.
  - The import refuses a page of another week (`IMPORT_WEEK_MISMATCH`), and counts cells it doesn't understand in `unrecognized_cells` rather than reading them as "available".
  - The extension's tests are `frontend/src/lib/mishmarotExtensionPackage.test.ts`. Page fixtures (`tests/parsers/mishmarot_page.py`) are synthetic: never commit a saved Mishmarot page. Installing and publishing: `extension/README.md`.
- **Mishmarot export** (schedule page → "ייצוא" → "ל-Mishmarot"): the same extension puts the week's saved schedule on Mishmarot's board. No backend part.
  - Flow: `read_board` → the web plans and shows a preview → `fill_board` reads the board again, fills free places and leaves the tab open, **unsaved**; the scheduler checks it and presses save there. So after a fill Mishmarot stays connected to the chosen department on purpose, and the dialog says so.
  - `extension/board.js` must never press save or publish, submit the form, or call `addMoreBox` (sent to Mishmarot's server right away). It never replaces or removes anybody, and refuses a board that saves by itself (`autosave_on`) or of another week or department.
  - `frontend/src/lib/mishmarotExport.ts` is the pure planning: which board rows take a shift (same hours; the user picks when that is unclear, kept in `localStorage` per location and department), who is added, already there, or not placed and why. The board has no roles and the export writes no hours, so differing hours are listed for the user to set.
  - Only the board with a row per shift (`light_m_shibutznew.asp`) is supported. In a cell's id the row comes first (`td-T-D`, `combo-T-D-N`), but in `tmishId-D-T` the day does; the real date is `actual-data-ss`, not `data-ss`.
  - The board's own scripts change what works there: Prototype.js 1.7 replaces `Array.from` with one that ignores the mapping function, and the members list (`membersActiveInDeps`) comes after the page has loaded. Until then Mishmarot refuses every placement, so the fill waits for it (`canPlace`).
  - `src/hooks/useMishmarotDepartments.ts` and `src/components/mishmarot/` (the department, the extension check, the failure messages) are shared with the sync. Tests: `mishmarotExtensionBoard.test.ts`, `mishmarotExport.test.ts`.
- **Saved copies** (`app/services/schedule_copy_service.py`, `/api/schedule-copies`): a scheduler can keep up to `MAX_SCHEDULE_COPIES` (2) named copies of a week's board (`ScheduleCopy`) beside the real schedule. `Assignment` is still the only real schedule: employees, mobile, the Yalam export, the carryover and the engine never read copies. Loading a copy only fills the web board's unsaved draft, and Smart Sync makes it real. `cards` is JSON without foreign keys, so a copy never blocks deleting a shift, role or employee; `load_copy` leaves out the cards whose ids are gone and reports them as `skipped`. Replacing a copy creates a new row in its slot, so a stale id can't overwrite a newer copy.
- **Engine isolation**: `app/engine` knows nothing about FastAPI or HTTP. Services load ORM data, build the engine's typed inputs (`app/engine/inputs.py`) and states, call the solver, and persist the results. Compare constraint types against `ConstraintType` members, not strings.
- **Web client**: every HTTP call goes through `frontend/src/api/client.ts` (`apiClient`). It attaches the Bearer token from `localStorage` and redirects to `/login` on a 401. Per-resource wrappers live in `src/api/<resource>.ts`. The UI is organized in `src/features/<domain>/` (pages, components, hooks); hooks that belong to no domain (e.g. `useHoldRepeat`) live in `src/hooks/`. Global state lives in `src/context/` (`AuthContext`, `LocationContext`). Shared types are in `src/types/index.ts`.
  - `src/App.tsx` holds the providers and the one route table. Signed-in pages are children of the `AppLayout` layout route; role-guarded groups are nested `ProtectedRoute` elements.
  - `src/components/layout/` is the signed-in frame: `AppLayout` (header + `<Outlet />` in an `ErrorBoundary`), `NavMenu`, `LocationSelect`, `UserArea`. `navItems.ts` lists the pages; its `MANAGE_ROLES` / `ADMIN_ROLES` also guard the routes, so the menu and the routes can't disagree.
- **Web server state** goes through TanStack Query, not `useEffect` + `useState`:
  - `src/api/queries.ts` holds the `queryOptions` (key + fetcher) of data more than one screen reads, so they share one cached copy. Data shaped for one screen keeps its options in that screen's hook.
  - `src/api/query.ts` holds the client defaults (one retry for network/5xx; failures logged, or toasted via `meta.errorTitle`) and `loadStatus(...queries)`, which gives a hook the `isLoading` / `loadError` shape the screens use.
  - Editable screens keep unsaved edits as a draft on top of the query data (`draft ?? server`), so a refetch never overwrites them. A save writes the result into the cache (`setQueryData`) and invalidates what else shows it.
  - A draft that belongs to one week or location is tagged with it and reset during render when it changes, so a late result (e.g. auto-assign) never lands on another week. See `useScheduleBoard` and `useAutoAssign`.
  - `AuthContext` drops the cache on login and logout, so one account never sees another's data.
- **Mobile client** follows the same structure: `mobile/api/*.ts`, `mobile/src/hooks/`, `mobile/src/types/`.

### Demo instance (`demo.autoshift.co.il`)
A public demo where every visitor gets a private, seeded sandbox with one click and no signup. It is a separate stack, so it never touches production data.

| Piece | Where |
|---|---|
| Stack | `docker-compose.demo.yml` (project `autoshift-demo`): the app on `${DEMO_HOST_PORT}`, and `demo-db` with no published port. Settings in `.env.demo` (gitignored), copied from `.env.demo.example` |
| Deploy | `bash deploy-demo.sh` on the server, run by hand: `git pull`, `down -v`, `up -d --build`. Production deploys never update the demo |
| API | `app/api/endpoints_demo.py` at `/api/demo`. `GET /status` and `POST /session` are public; `POST /switch` takes `get_current_user`. Everything returns 404 unless `DEMO_MODE=true` |
| Sandboxes | `app/services/demo_service.py`: `create_sandbox`, `switch_role`, `delete_sandbox`, `purge_expired` |
| Web | The public `/demo` route (`features/demo/DemoStartPage.tsx`) is the link to share. `DemoBanner` appears only when `/api/demo/status` says enabled. The demo has no accounts, so there `/login` redirects to `/demo` and the logout button is hidden |

- A sandbox is an `Organization` named `Demo-<token>` with one client, one location, 6 shifts (a guard and a supervisor shift per time of day, sharing 3 constraints-board rows), 2 roles, 12 employees and a manager, a demand template, constraints for the next two weeks (7-9 "cannot work" and 2-3 "prefer to" marks per employee, and two "can work long" marks for the manager and two of the employees), a default week for the manager and the first employee (it shows from the third week on), and two employees (`_ON_DEFAULTS`) with no saved marks at all, so their full default week applies from the first week. The manager is an employee of the location too (`User.employee_id` set), so they get shifts and their own constraints board works. Its users' emails end in `@demo.autoshift.co.il` and their passwords are random and never shown, so the only way in is a demo token. `POST /session` logs the visitor in as the manager; `POST /switch` swaps to the first employee of the same sandbox and back.
- **The demo DB is never migrated.** Every deploy deletes it and `create_all` builds the current schema on startup. Don't add Alembic steps for the demo.
- A lifespan task runs `purge_expired` every hour and deletes sandboxes older than `DEMO_SANDBOX_TTL_HOURS`. Most FKs have no `ON DELETE CASCADE`, so `delete_sandbox` deletes table by table in FK order. **A new table that references an organization, location, employee or user must be added to `delete_sandbox`.** `test_purge_deletes_every_row_of_expired_sandboxes` counts every table, but it only catches the gap when the sandbox or the test puts rows in the new table.
- When you change the seeded data, auto-assign must still fill the whole week (`test_fresh_sandbox_gets_a_full_schedule`).
- Abuse limits: `DEMO_MAX_SANDBOXES_PER_IP_PER_HOUR` and `DEMO_MAX_ACTIVE_SANDBOXES`, both answered with `AppError(DEMO_LIMIT_REACHED)` and 429. The per-IP limit is kept in memory and the cleanup runs in the app process, so both assume a single uvicorn process. The demo sits behind a Cloudflare Tunnel: its port is published on `127.0.0.1` only, and the per-IP limit reads the visitor's IP from `DEMO_CLIENT_IP_HEADER` (`CF-Connecting-IP`).
- The demo has no constraints import (neither the file upload nor the Yalam sync): `require_not_demo` in `app/api/dependencies.py` makes `import-html`, `import-sync`, `/api/external-accounts/*`, `PUT /api/locations/{id}/yalam-unit` and the schedule export (`/api/locations/{id}/yalam-export/*`) answer 404, `ConstraintsPage` hides the import button and `SchedulePage` hides the "ייצוא" menu (Yalam and Mishmarot). Otherwise any visitor could make the server sign in to Yalam with any login. Gate a new import route the same way.
- Keep `SOLVER_NUM_WORKERS` at 8 on the demo. Below about 6 workers CP-SAT can't prove a schedule optimal, so every auto-assign runs for the full `SOLVER_MAX_SECONDS` instead of about 0.3 s.
- The UI is Hebrew only. `docs/demo-walkthrough.md` is the English guide for visitors, linked from the README. It quotes Hebrew button labels, so update it when those screens change.

## Coding Rules

### Backend
1. **Every non-public route takes a role guard** from `app/api/dependencies.py`. Pick the lowest role that is allowed.
2. **Scope data for non-admins through `AccessScope`** in `app/api/access.py`; don't write the location/client checks by hand.
   - `AccessScope.of(current_user, include_own_location=...)` builds the scope. Pass `include_own_location=True` only on read-only routes, so an employee also sees their own location.
   - `scope.location_filter(<location_id column>)` filters a query, `scope.client_filter()` filters `Client` rows, and `scope.covers(location)` checks an already-loaded location.
   - `ensure_location_access(db, current_user, location_id)` checks one location id.
   - When the user is out of scope, return `404 "... not found or access denied"` so the response does not reveal that the resource exists (IDOR prevention). Keep 403 for role refusals.
3. **Use SQLAlchemy 2.0 style**: `select(...)` with `db.execute(...).scalars()` / `scalar_one_or_none()`, and `joinedload` to avoid N+1 queries. Don't use `db.query`.
4. **Every endpoint declares `response_model`** and takes a Pydantic input schema. Partial updates use `model_dump(exclude_unset=True)`. Validate numeric bounds with `Field(ge=...)`.
5. **Schema changes go through Alembic**: edit `models.py`, then run `alembic revision --autogenerate`, then review the migration. `Base.metadata.create_all` at startup does not migrate existing tables. Enum values stay lowercase.
   - The migration chain has no step that creates the tables, so `alembic upgrade head` fails on an empty DB. Never run it on one. Start the app instead: `init_schema()` in `app/core/database.py` sees that the DB has no tables, runs `create_all`, and stamps the Alembic head. After that, `alembic upgrade head` applies only new migrations. A DB that already has tables is never stamped.
   - The tests build their tables with `create_all` and never run a migration. Before deploying one, take a fresh dump of production's schema and run `python scripts/check_migrations.py`. It restores the dump into a throwaway Postgres, adds one synthetic row per table (nullable columns stay NULL), runs upgrade → downgrade to production's revision → upgrade, and reports the drift left against `models.py`. It only connects to its own DB on :5435 (`assert_throwaway_url`). One row per table can't stand in for real data, so a migration that changes existing rows still needs a review by hand.
6. **Keep bulk writes in one transaction.** Commit once at the end. Raise `HTTPException` with `status.HTTP_*` constants.
7. **Read config from env vars only, through `app/core/config.py`.** Add a new setting there and in `.env.example`. Never hardcode secrets or commit `.env`.
8. **Log through `logging.getLogger(__name__)`**, not `print`. Never log passwords, OTPs, or tokens.
9. Add type hints on function signatures and docstrings on public functions and endpoints. Comments are in English.
10. **Failures a user can act on raise `AppError(ErrorCode.X, message, status_code=...)`** from `app/core/errors.py`, in services and endpoints alike (e.g. "this location has no shift definitions"). Add a new code in three places: `ErrorCode` in `app/core/enums.py`, the `ErrorCode` union in `frontend/src/types/index.ts`, and the message catalog in `frontend/src/api/errors.ts`. The type check fails if the catalog is missing a code. `detail` stays a plain English string, because installed mobile builds read it as one. Never put exception text (`str(e)`) in a response; log it with `logger.exception`.

### Frontend / Mobile
1. Make HTTP calls only through the per-resource wrappers on top of `apiClient` (`frontend/src/api/`, `mobile/api/`). Do not call `axios` directly from components. Paths start with `/api/`.
2. Put shared types in `src/types/index.ts` and keep them in sync with the backend `XResponse` schemas.
3. Put domain logic in hooks (`frontend/src/features/<domain>/hooks/`, `mobile/src/hooks/`). Components focus on rendering.
4. Style with Tailwind utilities and shadcn/radix components on web, and NativeWind on mobile.
5. Run `npm run lint` in `frontend/` before finishing a web change.
6. Show user feedback as described in "User feedback (web)" and "User feedback (mobile)" below.
7. On web, import from other folders with `@/…` (→ `frontend/src/`). Keep `./` for the file's own folder and its subfolders. Lint rejects `../`.
8. On web, build controls from `src/components/ui/`: `Button` (variants primary, secondary, success, danger, ghost, outline, soft, link), `IconButton`, `Input` / `Select` / `Textarea`, and `FormField` (label + control + error or hint; link the error with `aria-describedby={fieldErrorId(id)}`).
   - An icon-only button is an `IconButton`: its required `label` is both the accessible name and the tooltip.
   - For a new look, add a variant or tone to the primitive instead of overriding its colors with `className`. Layout and padding classes are fine. A color tied to one place may stay a `className` (the schedule toolbar's solid action buttons and Unpublish, the orange "אילוצים" row button, the demo banner's buttons).
   - Native elements stay only where a primitive doesn't fit: the board and grid cells (`ConstraintsGrid`, `BoardCell`'s chips, the sidebar's shift-count chip), press-and-hold steppers (`DemandTemplateEditor`, `OptimizationWeightsModal`), tab and toggle buttons with ARIA roles (`WeeklyConstraintsBoard` tabs, `PositionPicker` chips), the `EmployeesTable` sort headers, checkbox / color / file inputs, and `HoursBox`'s inline time inputs.
   - Neutral colours are `slate-*` only (no gray, zinc, neutral or stone); lint enforces it.
   - Formatting: 4-space indent, LF, plain function components (no `React.FC`); `frontend/.editorconfig` sets it.

### User feedback (web)
Pick the channel by how much the message should interrupt, not by success vs. error:

| Situation | Channel |
|---|---|
| Action succeeded | `notify.success(title, description?)` (toast, auto-dismiss) |
| Consequential or irreversible action | `await useConfirm()({ title, description, confirmText, tone })`. Use a verb for `confirmText`, and `tone: 'danger'` for deletes |
| Action failed inside a form or dialog that stays open | `<InlineAlert variant="error">` in that form, or a field error when it maps to one field |
| Action failed from a toolbar button or a background save | `notify.error(err, '<what failed>')`. The reason comes from the error |
| Data a screen needs failed to load | An error state in place of the content (`InlineAlert` with a "נסה שוב" action). Hide or disable actions that would save over the missing data |
| Partial success the user must read | A warning `InlineAlert` in the dialog that started it |
| Background work (token refresh, prefetch) | Nothing; `logError` only |

- `src/api/errors.ts`: `toAppError(err, { byStatus?, byCode? })` turns anything thrown into `{ kind, status, code, message }`, where `message` is Hebrew. It keeps a catalog with one message per kind and per backend `ErrorCode`. Never show the backend's raw `detail`. Log errors with `logError`, which leaves out the Bearer header.
- `src/lib/notify.ts` is the only module that may import `toast` from sonner. Lint enforces this, together with `no-alert`.
- `src/components/ui/InlineAlert.tsx`; `src/context/confirmContext.ts` (`useConfirm`) with `ConfirmProvider.tsx`; `src/components/ErrorBoundary.tsx`, which wraps the app and each routed page.
- UI text is Hebrew.

### User feedback (mobile)
The same rule, with native channels. `Alert.alert` is the platform's confirm dialog, so mobile has no `useConfirm`.

| Situation | Channel |
|---|---|
| Action succeeded | `notify.success(title)` (a toast from the root `<Toaster>`), or nothing when the change is already on screen (schedule edits) |
| Consequential or irreversible action | `Alert.alert` with verb buttons, and `style: 'destructive'` for removals |
| Refusal or error while a `Sheet` is open | `Alert.alert`. The Sheet is a `Modal`, which is drawn above the toast |
| Action failed from a button (save, start editing) | `notify.error(err, '<what failed>')` |
| Error in a form | `<InlineAlert variant="error">` in the form, or the react-hook-form field text |
| Data a screen needs failed to load | `<InlineAlert>` with a "נסה שוב" action in place of the content. Keep Save disabled |
| Render crash | The route's `ErrorBoundary` export (`ErrorFallback`), set on the root layout and each tab screen |

- `mobile/api/errors.ts` mirrors `frontend/src/api/errors.ts`: the same kinds and Hebrew copy, `toAppError(err, { byStatus?, byCode? })`, and `logError`. It has no code catalog until a mobile endpoint sends an `ErrorCode`. Never read `response.data.detail`, and log with `logError` rather than `console.error(err)`, which would print the Bearer header.
- `mobile/src/lib/notify.ts` shows one toast at a time. The UI lives in `src/components/ui/toaster.tsx`, `src/components/ui/inline-alert.tsx`, and `src/components/error-fallback.tsx`.
- A failed React Query query keeps its last data. Use `isLoadingError` for "nothing to show" and `isRefetchError` for "an older copy is on screen".

### Tests
- Use pytest with the `client` and `db_session` fixtures from `tests/conftest.py`. Tables are created and dropped per test, and a real Postgres is required.
- Bypass auth with `login_as(app, user)` from `tests/factories.py`, which overrides every guard, and clear `app.dependency_overrides` afterwards. The same module builds test data: `admin_user`, `scheduler_user(locations, clients)`, `make_location`, `make_shift`, `make_employee`, `employee_user`, `make_position`.
- The `client` fixture shares the test's `db_session`, so commit the setup before calling the API.
- Every out-of-scope case has a test that expects the 404. Add one for each new scoped endpoint.
- API tests go in `tests/api/test_endpoints_<resource>.py`. Solver and constraint tests go in `tests/engine/`. Build engine constraint inputs with `constraint(...)` from `tests/engine/helpers.py`.

**Web (`frontend/`, Vitest + Testing Library).** Tests sit next to the code as `*.test.ts(x)`; the toolkit is in `src/test/`.
- `setup.ts` mocks `notify` and `logError` for every file, so don't mock them again; assert on `notify.success` etc. directly. A file that tests one of them opts out with `vi.unmock(...)`.
- `mockReset` is on: every mock goes back to its original implementation before each test. Set default answers in `beforeEach`, and don't call `vi.clearAllMocks()`.
- Mock the API layer (`vi.mock('@/api/<module>')`), not axios. When `src/api/queries.ts` also reads that module, mock it partially (`importOriginal`) so its other fetchers stay real. Build thrown errors with `apiError(status, code?, params?)`, `networkError()` and `timeoutError()` from `src/test/apiErrors.ts`.
- Pages and components: `renderWithProviders(ui, { user, route, routeState, locations, ... })` (query client, router, fake auth and location, the real confirm dialog). It returns `user` (userEvent) and `auth` (to check `login`/`logout`); a navigation away shows `getByTestId('current-path')`. Hooks: `createQueryWrapper()`, or `createProvidersWrapper()` when they read auth, location, the router or `useConfirm`. Test data: `src/test/fixtures.ts`.
- A mutation's `error` / `data` reaches the hook a tick after `act`, so assert it with `vi.waitFor`.
- Screens that use the Radix Slider need a `ResizeObserver` stub (jsdom has none); see `OptimizationWeightsModal.test.tsx`.
- Drag and drop: pass `dataTransfer: { getData / setData }` to `fireEvent.drop` / `dragStart` (jsdom has no DataTransfer); see `BoardCell.test.tsx`. A tooltip with line breaks: `getByTitle` collapses whitespace, so check it with `toHaveAttribute('title', ...)`.
- `npm run test:coverage` fails below the floors in `vite.config.ts` (`coverage.thresholds`). Raise them when coverage goes up. There is no CI, so run it before finishing a web change.

**E2E (`frontend/e2e/`, Playwright, Chromium).** `npm run e2e` drives the real app against a real backend; run it by hand before a release (it is not part of `npm test`).
- `playwright.config.ts` starts its own stack: `e2e/backend.mjs` (the e2e Postgres on :5434, then a `DEMO_MODE=true` uvicorn from `.venv` on :8010, every setting passed in the env) and Vite on :5180 proxying to it (`E2E_API_TARGET`). A running dev stack (8000 / 5173) and the pytest DB (5433) are left alone.
- Each test opens `/demo` (the `managerPage` fixture in `e2e/fixtures.ts`) and gets its own seeded sandbox, so tests share nothing and run in parallel (2 workers: each solve uses 8 threads). The banner's `switchToEmployee` / `switchToManager` give the employee's view.
- Setup the UI can't do goes through the `apiSession` fixture (an `APIRequestContext` signed in as a new sandbox's manager). In demo mode `/login` redirects to `/demo`, so `login.spec.ts` stubs `/api/demo/status` to `{ enabled: false }` with `page.route` and signs in, against the same backend, as an employee it created through the API. Emails are unique across the DB, so generate them.
- Select by role and visible Hebrew text, as the unit tests do; no test ids. Wait for a solve with `waitForResponse` on `auto-generate`: under a parallel run it can take several seconds.
- A failed test keeps a trace and a screenshot in `test-results/` (`npx playwright show-trace <trace.zip>`).

### Git
- **Never commit.** Leave every change uncommitted in the working tree so the user can review the full diff, even when a plan lists a commit step. Commit only when the user explicitly asks in that message.
- Use Conventional Commits with a scope, for example `feat(auth): ...`, `fix(docker): ...`, `refactor(auth_service): ...`. Mention Alembic migrations in the commit message.

## Known Gotchas (do not copy these patterns)
- `app/ai/*`, `app/api/endpoint_ai.py`, and `app/tasks/celery_worker.py` are **empty placeholders**. They are not wired up, and there is no Celery or Redis service.
- `app/core/config.py` is the only module that reads env vars; import its constants instead of calling `os.getenv`. It refuses to start without `DATABASE_URL` or `SECRET_KEY` (no fallback), so every compose file and test setup must provide one. With `ENVIRONMENT=production` (except the demo) it also refuses to start without `EXTERNAL_CREDENTIALS_KEY`, and anywhere it refuses a malformed one; elsewhere an empty key is derived from `SECRET_KEY`. Yalam drops connections from outside Israel, so production (in Germany) sets `YALAM_PROXY_URL` to an Israeli forward proxy; only `YalamClient` uses it. `ALGORITHM` comes from env (default `HS256`, HMAC only). Token lifetime comes from `ACCESS_TOKEN_EXPIRE_DAYS` (default 90); clients renew it through `POST /api/auth/refresh` (sliding session), and bumping `User.token_version` revokes all of a user's tokens.
- `eas update --environment <env>` **ignores `mobile/.env*`**: EAS CLI sets `EXPO_NO_DOTENV=1` and inlines only the variables stored on EAS. Set every `EXPO_PUBLIC_*` value an OTA update needs with `eas env:set`, or the bundle gets `undefined`.
