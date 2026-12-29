---
name: "Mutual Fund FAQ Assistant"
description: "Calm, trustworthy, facts-only reference tool design system for Indian retail mutual fund investors."
---

## Overview

Mutual Fund FAQ Assistant is a calm, clean, reference-first web application designed for everyday Indian retail investors seeking one quick, trustworthy fact about HDFC mutual fund schemes. The visual language avoids trading-app urgency, promotional clutter, and emotional color cues, favoring generous whitespace, crisp typography, and clear source attribution.

- **Personality:** Calm, factual, neutral, and dependable.
- **Style:** Minimalist reference tool with light off-white surfaces, crisp white cards, hairline borders, very soft shadows, and a single deep teal accent.
- **Do's and Don'ts:**
  - **Do** keep at least 16px body copy, aligned tabular numerals, ~12px rounded corners, and visible keyboard focus indicators.
  - **Do** use amber exclusively for factual notices and disclaimers.
  - **Don't** use red or green for figures, percentages, or metrics, as they suggest gains or losses.
  - **Don't** include charts, performance returns, star ratings, fund comparisons, buy/invest buttons, login chrome, stock photos, mascots, or third-party logos.

## Colors

A restrained light-mode palette anchored by an off-white canvas, pure white cards, dark slate text, and a single deep teal (`#0F766E`) accent for interactive actions, links, and focus states. Amber is reserved strictly for factual notices.

```yaml
colors:
  light:
    primary: "#0F766E"
    on-primary: "#FFFFFF"
    primary-container: "#E6F4F2"
    on-primary-container: "#0A4F49"
    secondary: "#466460"
    on-secondary: "#FFFFFF"
    secondary-container: "#E8F3F0"
    on-secondary-container: "#181C1C"
    background: "#F7FAF8"
    on-background: "#181C1C"
    surface: "#F7FAF8"
    surface-container-lowest: "#FFFFFF"
    surface-container-low: "#F1F4F3"
    surface-container: "#EBEFED"
    surface-container-high: "#E5E9E7"
    on-surface: "#181C1C"
    on-surface-variant: "#3E4947"
    outline: "#6E7977"
    outline-variant: "#D3DDD9"
    notice: "#FEF3C7"
    on-notice: "#78350F"
    notice-border: "#F59E0B"
```

## Typography

**Inter** serves as the unified sans-serif typeface for both headings and body copy, chosen for its open apertures, crisp legibility at 16px+, and clean tabular numerals (`tabular-nums`). **Spline Sans Mono** is available for structured metadata if needed.

```yaml
typography:
  headline-lg:
    fontFamily: "Inter"
    fontSize: 28px
    fontWeight: 600
    lineHeight: 36px
    letterSpacing: -0.4px
  headline-md:
    fontFamily: "Inter"
    fontSize: 22px
    fontWeight: 600
    lineHeight: 30px
    letterSpacing: -0.2px
  title-lg:
    fontFamily: "Inter"
    fontSize: 18px
    fontWeight: 600
    lineHeight: 26px
    letterSpacing: -0.1px
  title-md:
    fontFamily: "Inter"
    fontSize: 16px
    fontWeight: 600
    lineHeight: 24px
  body-lg:
    fontFamily: "Inter"
    fontSize: 17px
    fontWeight: 400
    lineHeight: 26px
  body-md:
    fontFamily: "Inter"
    fontSize: 16px
    fontWeight: 400
    lineHeight: 24px
  body-sm:
    fontFamily: "Inter"
    fontSize: 14px
    fontWeight: 400
    lineHeight: 20px
  label-lg:
    fontFamily: "Inter"
    fontSize: 16px
    fontWeight: 500
    lineHeight: 22px
  label-md:
    fontFamily: "Inter"
    fontSize: 14px
    fontWeight: 500
    lineHeight: 20px
  label-sm:
    fontFamily: "Inter"
    fontSize: 13px
    fontWeight: 500
    lineHeight: 18px
```

## Layout & Spacing

Desktop-first responsive layout featuring a slim left reference sidebar (`260px` on desktop, collapsible or stacked cleanly on smaller viewports) paired with a centered main column (`760px` max width). A strict 8px spacing rhythm ensures generous breathing room around the question and answer flow.

```yaml
spacing:
  gutter-xs: 4px
  gutter-sm: 8px
  gutter-md: 16px
  gutter-lg: 24px
  gutter-xl: 32px
  section: 48px
  page-margin: 24px
```

## Elevation & Depth

Hierarchy relies on tonal contrast between the off-white background (`#F7FAF8`) and white cards (`#FFFFFF`), reinforced by 1px hairline borders (`#D3DDD9`) and very soft ambient shadows (`0 1px 3px rgba(24, 28, 28, 0.04)`). No heavy drop shadows, blur effects, or translucent glass layers are used.

## Shapes

Cards, input containers, and interactive buttons use approachable `12px` rounded corners (`rounded-md` / `rounded-DEFAULT`), with `8px` (`rounded-sm`) for compact badges or nested controls and `9999px` (`rounded-full`) for pill tags.

```yaml
rounded:
  sm: 8px
  DEFAULT: 12px
  md: 12px
  lg: 16px
  full: 9999px
```

## Motion & Micro-interaction

Transitions are crisp and understated, limited to color, border, and focus-ring states. Keyboard focus rings use a high-contrast `2px` deep teal outline with `2px` offset. Nothing loops or animates layout properties.

```yaml
motion:
  state-change:
    duration: 120ms
    delay: 0ms
    timingFunction: ease-out
  surface-enter:
    duration: 200ms
    delay: 0ms
    timingFunction: cubic-bezier(0.2, 0, 0, 1)
```

## Voice & Content Strategy

- **Tone of voice:** Calm, direct, neutral, and strictly factual. Never persuasive or advisory.
- **Capitalisation:** Sentence case for headings, buttons, and example prompts; exact official scheme names preserved.
- **Constraints:** Every answer is concise (at most three sentences) and cites exactly one external source link alongside the last-updated date.
- **Numbers & dates:** Tabular numerals (`tabular-nums`) for percentages, rupee amounts, and dates (e.g., `27 Dec 2026`).

## Components

Component implementations live as individual HTML sticker sheet files in
`components/`. Each file contains the canonical, styled HTML components with
`<!-- COMPONENT: name -->` comment markers. Read each file before use.

- **Button** → `@components/button.html` — `button-primary`, `button-icon`, `button-with-icon`
- **Card** → `@components/card.html` — `card-elevated`, `card-action`, `card-interactive`, `card-interactive-2`
- **Input Field** → `@components/input-field.html` — `input-field-text`, `input-field-icon`
- **Typography** → `@components/typography.html` — `typography-display`, `typography-body`, `typography-label`
