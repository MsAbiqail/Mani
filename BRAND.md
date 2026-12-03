# MANI Visual System

The attached Figma screenshots are the visual reference for this implementation. Values below are sampled/estimated from the screenshots and should be replaced with exact Figma tokens when available.

## Identity

- Primary mark: two angular M forms in deep forest and teal, representing motion brought into balance.
- Wordmark: uppercase MANI, widely tracked, clean sans-serif.
- Tagline: Personal finance, made clear.
- `static/mani-mark.svg`: screenshot-derived vector mark used in the navigation, assistant, empty state, and favicon. It is an approximation, not an exported Figma source; swap in the approved SVG export to guarantee exact geometry.

## Palette

| Token | Light | Dark | Use |
| --- | --- | --- | --- |
| Page background | `#F4F3ED` | `#0E302A` | Main canvas |
| Surface | `#FFFEFA` | `#17201F` | Navigation and content surfaces |
| Ink | `#171B1A` | `#F2F2EC` | Primary text |
| Forest | `#173C34` | `#E9EEE9` | Primary action and dark-theme emphasis |
| Teal | `#2B8874` | `#71C2AA` | Brand accent, focus, progress |
| Muted text | `#707873` | `#A5B1AA` | Supporting information |
| Border | `#D4D7D0` | `#35433E` | Dividers and control boundaries |
| Warning | `#95621F` | `#E7BD78` | Budget warnings |
| Danger | `#A3443D` | `#E49A91` | Destructive actions and exceeded limits |

Theme tokens and component styling live in `static/styles.css`; dark theme is user-selectable and persisted in local storage.

## Type and Components

- UI: system sans-serif stack for reliable offline rendering.
- Financial values: tabular monospace numerals.
- Controls and panels: restrained 5-7px corners, hairline borders, minimal shadows.
- Active navigation: teal underline on desktop, left-edge accent on compact menus.
- Motion: short opacity and progress transitions only; reduced-motion preferences are respected.

## Scope

The current product contains dashboard, transaction, budget, savings, reports, insights, notifications empty state, and the Mani Assistant. It does not yet contain payment confirmations, settings pages, or legal pages; no mock screens or fake account notifications are presented as functional features.
