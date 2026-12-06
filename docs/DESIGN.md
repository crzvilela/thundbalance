# Design rules (final pass)

The short version of how the site looks and why. The details of the tokens and of every component are in [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md); the responsive rules are there too ("Responsive rules"). This page is what to follow when you add or change something.

The brand does not change: logo, the green and the dark look stay. The landing keeps its own sharp-edged, editorial style (it is built from the text and styles the studio owner edits); the client area, the trainer area and the panel use the rounded system below.

## Spacing: a scale of 4 / 8 px
Use the Tailwind steps that are multiples of 4 px: `1` (4), `2` (8), `3` (12), `4` (16), `6` (24), `8` (32), `10` (40), `12` (48), `16` (64), `20` (80). Nothing in between (`2.5`, `3.5`, `[13px]`) for layout.
| Where | Value |
|---|---|
| Side padding of a page | 16 px on a phone (`px-4`), 24 px from `sm` |
| Between fields of a form | 24 px (`gap-6`); label to field 8 px |
| Between cards of a grid | 16 px (`gap-4`) in the apps, 32 px (`gap-8`) on the landing |
| Between sections of the landing | `py-20` on a phone, `md:py-40` from a tablet |
| Inside a card | `p-6`, `md:p-10` for a big one |

## Typography
- Titles and numbers: **Bebas Neue** (the headings already use it); text: **Inter**. Fonts are self-hosted (`@fontsource`), `font-display: swap`. No external font or CDN.
- Page title: `text-display` (fluid, `clamp(2.25rem, 9vw, 3rem)`, `text-display-lg` from `md`). Then `text-h1` / `text-h2` / `text-h3`, body `text-base`, small `text-sm`, eyebrow `text-eyebrow` + `uppercase tracking-widest`.
- Titles balance their lines and never break a word; paragraphs use `text-wrap: pretty`. A line of text should not pass about 70 characters (`max-w-prose` or a `max-w-*`).
- Fields are 16 px on a phone so iOS does not zoom.

## Buttons
Only `<Button>` (`src/components/ui`). Three looks: **primary** (green, the one action of the screen), **secondary** / `outline` (outlined), **ghost** (no border). Plus `danger` for destructive actions. One radius (`--radius-control`), minimum height 44 px, a visible focus ring, hover / active / disabled defined, `loading` for anything that sends. On the landing the button is the editable `EditableCtaButton` / `EditableText as="button"`: square, uppercase, with the `btn-busy` class and `aria-busy` while it sends (spinner after the label).

## Cards and surfaces
`<Card>`: a thin border (`border-line`) on the dark background, **no heavy shadow on top of the border**. Radius `--radius-card` (big cards) or `--radius-card-sm`. Badges: `<Badge tone>`. Icons: one family, one stroke width (the inline SVG icons already in the project, drawn with `currentColor`).

## Forms
A visible label above every field, a field at least 44 px high, the error under the field in `text-danger-text` with `aria-invalid` and `aria-describedby`, success as a `role="status"` notice, the submit button disabled and in `loading` while it sends. The landing contact form uses the same states with its own colours (`aria-[invalid=true]` border, hover and focus ring).

## Motion
150 to 250 ms for hover and focus (`transition-colors duration-200`). Sections of the landing fade in when they enter the screen (`.landing-reveal`, CSS only, opacity only, only where the browser supports `animation-timeline: view()`, never in the editor). Everything stops with `prefers-reduced-motion`. No animation delays the first paint.

## Breakpoints
| Name | From | Typical change |
|---|---|---|
| (base) | 0 | one column, bottom navigation in the client area, bottom sheets |
| `sm` | 640 px | centred dialogs, two columns of small cards |
| `md` | 768 px | two columns of forms, the title grows |
| `lg` | 1024 px | three columns (prices, trainers), the side menu of the panel |
| `xl` | 1280 px | the widest layouts (`max-w-7xl`) |
Below 1024 px the three prices of each type stack in one column (at 768 px three columns cut the price). Nothing scrolls sideways from 320 px to 1920 px.

## Things that look right but break the page (found in the audit)
- A `grid` without `grid-cols-*` has one automatic column that grows to its widest child (a date field, a long label) and pushes the page sideways. The base layer of `index.css` now gives every `.grid` a single `minmax(0, 1fr)` column; a `grid-cols-*` class still wins.
- Never measure overflow with `window.innerWidth` on an emulated phone: Chrome widens it to fit the content. Use `document.documentElement.clientWidth` (as `tests/responsive/responsive.mjs` does).
- A link with an arrow (`Ver todas →`) takes `whitespace-nowrap`, otherwise the arrow falls to a second line.

## Adding a component
1. Look in `src/components/ui` first: is there a button, card, badge, field or modal that does it?
2. If not, create it there (one file, props for the variants, tokens only: `border-line`, `rounded-card`, `text-accent-text`, never loose colours or pixel values), export it from `index.js` and give it a case in `ui.spec.jsx` (axe).
3. Use the spacing scale and the 44 px target; make it work at 320 px.
4. Add the files that use it to `MIGRATED` in `src/designSystem.test.js`.
5. Run `npm run lint`, `node --test "src/**/*.test.js"`, `npx vitest run`, `npm run build && npm run check:size` and `npm run test:responsive`.

## Checking
`npm run test:responsive` (Playwright with the installed Chrome) loads the main pages at 320, 390 and 768 px and fails on sideways scroll, cut text, targets under 44 px or content under a fixed bar. Screenshots before and after the last pass are in `docs/design-review/`.
