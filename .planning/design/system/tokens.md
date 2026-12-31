# Design Tokens: ragPOC web UI

**Created**: 2026-11-17
**Status**: approved by owner choices (system phase); binding for features 6 and 7
**Personality**: clean and professional, "ink + one accent", dark only
**Context**: one laptop-width screen (documents panel + ask panel) for team and client demos (PRD L20, Phase 4)

Rules:
- Every color, size, radius and shadow in UI code comes from this file. No Tailwind default colors, no arbitrary values.
- Amber (`--color-accent`) is reserved for **selection and citations** only. Status never uses amber, so "selected" and "status" never read alike.
- Status is never shown by color alone: every status badge has an icon and a text label.
- Dark only. All text tokens pass WCAG AA (4.5:1) on every surface; control borders pass 3:1 (WCAG 1.4.11). Ratios below are computed, not estimated.

---

## Colors

### Surfaces

| Token | Value | Usage |
|---|---|---|
| `--color-bg` | `#0E1013` | Page background |
| `--color-surface` | `#16191E` | Panels (documents panel, ask panel) |
| `--color-surface-raised` | `#1F232A` | Cards inside panels, answer block, hovered rows, menus |
| `--color-border` | `#2B3039` | Dividers and panel edges (decorative) |
| `--color-border-control` | `#6B7380` | Input, checkbox and button outlines (3.98 / 3.68 / 3.29 on bg / surface / raised) |

### Text

| Token | Value | On bg / surface / raised | Usage |
|---|---|---|---|
| `--color-text` | `#ECEEF1` | 16.39 / 15.16 / 13.56 | Body text, answer text, headings |
| `--color-text-secondary` | `#A9B0BB` | 8.72 / 8.07 / 7.22 | Filenames' metadata, labels, source snippets |
| `--color-text-muted` | `#858D99` | 5.69 / 5.26 / 4.70 | Timestamps, scores, helper text |

### Actions

| Token | Value | Usage |
|---|---|---|
| `--color-primary` | `#ECEEF1` | Primary button fill (the one main action per panel: Upload, Ask) |
| `--color-primary-hover` | `#D3D8DF` | Primary hover |
| `--color-on-primary` | `#0E1013` | Text on primary (16.39 on primary, 13.30 on hover) |
| `--color-accent` | `#F2B544` | Selected-document marker, citation markers `[1]`, focus ring (10.41 on bg) |
| `--color-on-accent` | `#0E1013` | Text on an amber fill (10.41) |

### Status

| Token | Value | On bg / surface / raised | Usage |
|---|---|---|---|
| `--color-success` | `#5CC38E` | 8.76 / 8.10 / 7.25 | `INDEXED` |
| `--color-info` | `#7EA9E6` | 7.90 / 7.30 / 6.53 | `PROCESSING`, uploading |
| `--color-error` | `#F2786D` | 6.97 / 6.45 / 5.77 | `FAILED`, `UNAVAILABLE`, validation errors |

Status tints (badge backgrounds) are the status color at 14% opacity over the surface: `--color-success-tint: rgba(92, 195, 142, 0.14)`, `--color-info-tint: rgba(126, 169, 230, 0.14)`, `--color-error-tint: rgba(242, 120, 109, 0.14)`. Badge text uses the full status color, not the tint.

No warning color: nothing in the UI is a warning, and amber is taken by the accent.

---

## Typography

- UI font: **IBM Plex Sans** (400, 500, 600). Professional, distinctive, not a default AI-template font.
- Data font: **IBM Plex Mono** (400, 500) for scores, ids and counts only (`font-variant-numeric: tabular-nums`).
- Self-hosted through `@fontsource/ibm-plex-sans` and `@fontsource/ibm-plex-mono` (bundled by Vite). No Google Fonts call during a demo.

| Token | Size / weight / line-height | Usage |
|---|---|---|
| `--text-h1` | 22px / 600 / 1.3 | App title in the header (one per page) |
| `--text-h2` | 16px / 600 / 1.4 | Panel titles ("Documents", "Ask") |
| `--text-body` | 15px / 400 / 1.6 | Answer text, document names, input text |
| `--text-body-strong` | 15px / 500 / 1.6 | Selected document name, button labels |
| `--text-sm` | 13px / 400 / 1.5 | Source snippets, helper text, failure reasons |
| `--text-caption` | 12px / 500 / 1.4 | Badges, timestamps, scores (mono for numbers) |
| `--text-metric` | 22px / 500 / 1.3, IBM Plex Mono, tabular nums | Headline metric values (Recall@5, MRR) in the Evaluation run card (added 2026-12-30, `rag-eval-ui`) |

Hierarchy comes from weight and color (`text` vs `text-secondary` vs `text-muted`), not from many sizes.

---

## Spacing (4px base)

| Token | Value | Usage |
|---|---|---|
| `--space-1` | 4px | Icon to label, badge padding (vertical) |
| `--space-2` | 8px | Between related items, badge padding (horizontal), list row gap |
| `--space-3` | 12px | Row padding, input padding |
| `--space-4` | 16px | Card padding, gap between cards |
| `--space-6` | 24px | Panel padding |
| `--space-8` | 32px | Gap between the two panels, header height padding |
| `--space-12` | 48px | Empty-state vertical padding |

---

## Radius

| Token | Value | Usage |
|---|---|---|
| `--radius-badge` | 4px | Status badges, citation markers |
| `--radius-control` | 6px | Buttons, inputs, checkboxes (4px) |
| `--radius-card` | 8px | Cards, answer block, source cards |
| `--radius-panel` | 10px | The two panels |

---

## Shadows

Dark UI: depth comes from surface steps and borders, not shadows. Only floating layers use a shadow.

| Token | Value | Usage |
|---|---|---|
| `--shadow-none` | `none` | Panels and cards |
| `--shadow-float` | `0 8px 24px rgba(0, 0, 0, 0.5), 0 0 0 1px #2B3039` | Toasts, tooltips, the Evaluation question drawer (added 2026-12-30, `rag-eval-ui`) |
| `--focus-ring` | `0 0 0 2px #0E1013, 0 0 0 4px #F2B544` | Every focusable element (`:focus-visible`) |

---

## Motion

| Token | Value | Usage |
|---|---|---|
| `--duration-fast` | 120ms | Hover, press |
| `--duration-base` | 200ms | Panel content, toast, row status change |
| `--ease-out` | `cubic-bezier(0.2, 0, 0, 1)` | Everything that enters |
| `--duration-stagger` | 40ms | Delay between source rows appearing |
| `--duration-caret` | 1s | Streaming caret blink period |
| `--duration-skeleton` | 1.5s | Skeleton pulse period |
| `--motion-offset` | 4px | Slide distance for rows and toasts |
| `--skeleton-opacity-min` | 0.5 | Low point of the skeleton pulse |
| `--toast-timeout` | 5s | Auto-hide for non-error toasts (not motion; unchanged by reduced motion) |

`prefers-reduced-motion: reduce` sets `duration-fast`, `duration-base` and `duration-stagger` to 0ms and stops the caret blink and skeleton pulse. Spinners keep turning (they carry state). The streaming answer never animates per token (text just appends).

---

## Sizes

| Token | Value | Usage |
|---|---|---|
| `--size-header` | 64px | App header height |
| `--size-row` | 44px | Document rows and source rows (minimum height) |
| `--size-control` | 32px | Minimum height of buttons, inputs, chips |
| `--bar-selected` | 3px | Selected-row left bar width (`accent`) |
| `--border-dragover` | 2px | Drop zone border width while dragging (`text` color) |
| `--border-tab` | 2px | Selected tab underline width (`text` color; added 2026-12-30, `rag-eval-ui`) |
| `--underline-match` | 2px | Matched evidence underline thickness in chunk cards (`success` color; added 2026-12-31, `eval-ui-questions`) |
| `--size-docs-panel` | 360px | Documents panel width (added 2026-11-19, plan review N2) |
| `--size-answer-max` | 760px | Answer column max width |
| `--size-app-min` | 1280px | Page minimum width; below it the page scrolls horizontally |
| `--size-drawer` | 440px | Evaluation question drawer width (added 2026-12-31, `eval-ui-questions`) |

---

## Layout

- Target width 1280px to 1600px (laptop, PRD L20). Minimum supported 1280px; below that the page scrolls horizontally. Mobile and tablet layouts are out of scope (PRD B12), so the usual 375/768 breakpoints are deliberately not designed.
- Two panels side by side: documents 360px fixed, ask panel fills the rest (max content width 760px for answer readability).

---

## CSS variables

```css
:root {
  color-scheme: dark;

  --color-bg: #0E1013;
  --color-surface: #16191E;
  --color-surface-raised: #1F232A;
  --color-border: #2B3039;
  --color-border-control: #6B7380;

  --color-text: #ECEEF1;
  --color-text-secondary: #A9B0BB;
  --color-text-muted: #858D99;

  --color-primary: #ECEEF1;
  --color-primary-hover: #D3D8DF;
  --color-on-primary: #0E1013;
  --color-accent: #F2B544;
  --color-on-accent: #0E1013;

  --color-success: #5CC38E;
  --color-info: #7EA9E6;
  --color-error: #F2786D;
  --color-success-tint: rgba(92, 195, 142, 0.14);
  --color-info-tint: rgba(126, 169, 230, 0.14);
  --color-error-tint: rgba(242, 120, 109, 0.14);

  --font-sans: 'IBM Plex Sans', system-ui, sans-serif;
  --font-mono: 'IBM Plex Mono', ui-monospace, monospace;

  --space-1: 4px;
  --space-2: 8px;
  --space-3: 12px;
  --space-4: 16px;
  --space-6: 24px;
  --space-8: 32px;
  --space-12: 48px;

  --radius-badge: 4px;
  --radius-control: 6px;
  --radius-card: 8px;
  --radius-panel: 10px;

  --shadow-float: 0 8px 24px rgba(0, 0, 0, 0.5), 0 0 0 1px #2B3039;
  --focus-ring: 0 0 0 2px #0E1013, 0 0 0 4px #F2B544;

  --duration-fast: 120ms;
  --duration-base: 200ms;
  --ease-out: cubic-bezier(0.2, 0, 0, 1);
  --duration-stagger: 40ms;
  --duration-caret: 1s;
  --duration-skeleton: 1.5s;
  --motion-offset: 4px;
  --skeleton-opacity-min: 0.5;
  --toast-timeout: 5s;

  --size-header: 64px;
  --size-row: 44px;
  --size-control: 32px;
  --bar-selected: 3px;
  --border-dragover: 2px;
  --border-tab: 2px;
  --underline-match: 2px;
  --size-docs-panel: 360px;
  --size-answer-max: 760px;
  --size-app-min: 1280px;
  --size-drawer: 440px;
}

@media (prefers-reduced-motion: reduce) {
  :root {
    --duration-fast: 0ms;
    --duration-base: 0ms;
    --duration-stagger: 0ms;
  }
}
```

## Tailwind config (`theme`, not `extend`, for colors)

Colors replace the Tailwind palette entirely, so a default class like `bg-blue-500` fails the build instead of slipping in.

```ts
// tailwind.config.ts
export default {
  theme: {
    colors: {
      transparent: 'transparent',
      current: 'currentColor',
      bg: 'var(--color-bg)',
      surface: { DEFAULT: 'var(--color-surface)', raised: 'var(--color-surface-raised)' },
      border: { DEFAULT: 'var(--color-border)', control: 'var(--color-border-control)' },
      text: { DEFAULT: 'var(--color-text)', secondary: 'var(--color-text-secondary)', muted: 'var(--color-text-muted)' },
      primary: { DEFAULT: 'var(--color-primary)', hover: 'var(--color-primary-hover)', on: 'var(--color-on-primary)' },
      accent: { DEFAULT: 'var(--color-accent)', on: 'var(--color-on-accent)' },
      success: { DEFAULT: 'var(--color-success)', tint: 'var(--color-success-tint)' },
      info: { DEFAULT: 'var(--color-info)', tint: 'var(--color-info-tint)' },
      error: { DEFAULT: 'var(--color-error)', tint: 'var(--color-error-tint)' },
    },
    fontFamily: {
      sans: ['var(--font-sans)'],
      mono: ['var(--font-mono)'],
    },
    spacing: {
      0: '0', 1: 'var(--space-1)', 2: 'var(--space-2)', 3: 'var(--space-3)', 4: 'var(--space-4)',
      6: 'var(--space-6)', 8: 'var(--space-8)', 12: 'var(--space-12)',
    },
    borderRadius: {
      none: '0', badge: 'var(--radius-badge)', control: 'var(--radius-control)',
      card: 'var(--radius-card)', panel: 'var(--radius-panel)', full: '9999px',
    },
    extend: {
      fontSize: {
        h1: ['22px', { lineHeight: '1.3', fontWeight: '600' }],
        h2: ['16px', { lineHeight: '1.4', fontWeight: '600' }],
        body: ['15px', { lineHeight: '1.6' }],
        sm: ['13px', { lineHeight: '1.5' }],
        caption: ['12px', { lineHeight: '1.4', fontWeight: '500' }],
      },
      boxShadow: { float: 'var(--shadow-float)', focus: 'var(--focus-ring)' },
      transitionDuration: { fast: 'var(--duration-fast)', base: 'var(--duration-base)' },
      transitionTimingFunction: { out: 'var(--ease-out)' },
      width: { 'docs-panel': '360px' },
      height: { header: 'var(--size-header)' },
      minHeight: { row: 'var(--size-row)', control: 'var(--size-control)' },
      maxWidth: { answer: '760px' },
      minWidth: { app: '1280px' },
    },
  },
}
```

Tailwind is the expected styling tool for feature 7 (Vite + React + TS, PRD L20); the CSS variables work without it.
