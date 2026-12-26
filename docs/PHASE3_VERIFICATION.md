# Phase 3 verification — UX, accessibility, themes, and localization

**Date:** 2026-12-26  
**Branch:** `arena/d43d4b35-traintrack`  
**Scope:** Core Phase 3 only. Optional Phase 8 expansion, push, PR, deployment, and remote CI are excluded.

## Implemented

- Reorganized the top bar, sidebar, map controls, and detail panel for desktop and small mobile screens. Fixed the mobile detail-panel cascade so it uses the full viewport width.
- Added truthful initial-loading, refresh-error, offline, stale, empty, and success states with retry/dismiss actions.
- Added a shared translation catalog for English, Hindi, and Bengali, including interpolation and known API enum labels. The catalog has **214 keys per language** with matching keys and interpolation fields.
- Renamed the product/metadata to **Bharat Rail 2D** and retained the existing storage keys for backward-compatible operator preferences.
- Added theme-token canvas palettes, theme-aware SVG colors, and non-color delayed/selected marker cues.
- Added proper ARIA tabs with arrow/Home/End navigation and roving focus, labelled filters, live regions, progress semantics, and accessible control names.
- Added modal settings/rule panels with a portal, inert app background, initial control focus, Tab containment, Escape dismissal, backdrop dismissal, and trigger-focus restoration.
- Replaced the DOM index's silent 250-row cap with independent 100-row pages for trains and stations.
- Honored reduced motion in map animation/follow behavior and disabled automatic replay playback when requested; manual replay scrubbing remains available.

## Automated gates

| Check | Result |
|---|---|
| Frontend Vitest | **42 passed across 10 files** |
| Frontend TypeScript | `npm run typecheck` passed |
| Frontend ESLint | `npm run lint` passed |
| Frontend production build | `npm run build` passed |
| Backend Ruff | `ruff check app tests scripts` passed |
| Backend pytest | **76 passed** in 4.44 s; one existing non-fatal Starlette deprecation warning |

The new frontend regressions cover translation key/placeholder parity, rendered language changes, known token/severity localization, keyboard tab navigation, modal focus and focus restoration, focus trapping, large-roster pagination, axe checks, canvas theme-token lookup, and reduced-motion replay in both preference states.

## Real-browser smoke

A headless Chromium smoke run used the production Next.js server and the local FastAPI server with the representative RailGrid database. The browser dependency was temporary verification tooling and is not a project runtime dependency.

| Flow | Verified result |
|---|---|
| Desktop 1440×900 | Correct 2D title/metadata, populated train list, canvas, and detail panel |
| Language/theme | Hindi title and search copy rendered; light theme applied (`rgb(238, 242, 247)` body background) |
| Map settings panel | First checkbox focused; app shell inert; Escape closed panel and restored trigger focus |
| Alert-rules panel | First numeric input focused; Escape closed panel |
| Tabs and details | Arrow-key tab navigation, train selection, historical replay panel, and close flow passed |
| Mobile 390×844 | `scrollWidth = 390`, body width = 390; final detail panel left/right = 0/390 and width = 390 |
| DOM alternative | **200 bounded rows and two pagers** after data-loaded wait; independent train/station pages covered by unit tests |
| Print media | Top bar and sidebar `display: none`; detail panel remains `display: block` |
| Browser axe | WCAG 2 A/AA and 2.1 A/AA scan reported **0 serious and 0 critical violations**, including color-contrast rules |
| Runtime errors | **0 page errors** |

The jsdom axe regression disables color contrast because jsdom has no layout engine; the real-browser scan includes it. No physical screen-reader or physical touch-device test was available, so those remain manual release checks rather than claimed results.

## Exclusions and follow-up

- Docker is unavailable locally (`docker: command not found`); container smoke remains a Phase 7 release gate.
- GitHub Actions has not run remotely; no push, PR, deployment, or remote CI was performed.
- Dense real-network rendering, clustering, spatial culling, minimap, and measurement are Phase 4 work, not silently claimed here.
