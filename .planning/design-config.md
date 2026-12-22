# Design Config: ragPOC web UI

**Created**: 2026-11-17 (`/spartan:ux system`)

## Project
- **What**: one-screen document Q&A web UI (upload, live status, ask with streamed answer and sources). Vite + React + TS SPA served by Go (PRD L20).
- **Who**: the owner and team presenting to colleagues and clients. Single user, laptop width.
- **Industry**: B2B / developer tooling demo.

## Design Personality
Clean and professional (Linear/Stripe calm), "ink + one accent": near-white ink actions on a dark UI, amber as the only accent, reserved for selection and citations. Credible, quiet, content first: the answer and its sources are the hero, not the chrome.

## Theme
Dark only (owner choice). Known trade-off: dark UIs can wash out on projectors; all text is kept at or above WCAG AA on every surface to limit it.

## Color Palette
Primary `#ECEEF1` (on-primary `#0E1013`), accent `#F2B544`, bg `#0E1013`, surface `#16191E`, raised `#1F232A`, success `#5CC38E`, info `#7EA9E6`, error `#F2786D`. Full list: `.planning/design/system/tokens.md`.

## Fonts
IBM Plex Sans (UI), IBM Plex Mono (numbers, scores). Self-hosted via `@fontsource`.

## Spacing & Radius
4px base. Radius: badge 4, control 6, card 8, panel 10.

## Reference apps
Not asked in the system session (optional). Implied by the personality: Linear, Stripe dashboard.

## Avoid
Purple/violet gradients, neon on dark, glassmorphism, blob backgrounds, generic hero illustrations, Inter/Roboto, amber used for status, status shown by color alone.

## AI Asset Generation
Not configured.
