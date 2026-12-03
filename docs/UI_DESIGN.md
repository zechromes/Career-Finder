# UI design

How the Career Finder interface looks and behaves, and the rules for changing it. It
describes the code in `frontend/src/` as it is; when the two disagree, the code wins and
this file should be fixed.

Stack: Vue 3, Tailwind CSS 3 (`darkMode: 'class'`), Heroicons (`@heroicons/vue/24/outline`).
Shared styles live in [style.css](../frontend/src/style.css); theme settings in
[tailwind.config.js](../frontend/tailwind.config.js).

## Principles

- **Evidence first.** Every verdict is shown with the quotes behind it. Missing evidence
  ("unknown") is shown separately from a demonstrated gap ("not met").
- **Calm and readable.** Slate neutrals, one accent colour (indigo), colour used only to
  carry meaning (verdicts, warnings, errors).
- **Accessible by default.** Keyboard reachable, visible focus, labelled regions, works in
  both themes, with reduced motion and in forced-colours mode.
- **Use the shared primitives.** Reach for `.panel`, `.field`, `.btn-primary` and friends
  before writing new utility stacks.

## Colour

Tailwind's default palette, used by role:

| Role | Light | Dark |
| --- | --- | --- |
| Page background | `slate-50` | `slate-950` |
| Surface (panels, fields) | `white` | `slate-900` |
| Border | `slate-200` | `slate-700` (fields, buttons); `slate-800` (panels, cards, header, footer) |
| Body text | `slate-900` | `slate-100` |
| Secondary text | `slate-600` | `slate-300` |
| Accent (links, primary buttons, focus) | `indigo-600` / `indigo-700` | `indigo-300` |
| Accent tint (chips, hover) | `indigo-50` | `indigo-950` |
| Warning ("Check before sending") | `amber-50` bg, `amber-900` text | `amber-950` bg, `amber-200` text |

**Verdict colours** come only from [fitCategory.ts](../frontend/src/utils/fitCategory.ts),
shared by the table, cards and job details:

| Verdict | Label | Chip |
| --- | --- | --- |
| `strong_match` | Strong match | emerald 50 / 800 (dark: 950 / 300) |
| `review` | For review | amber 50 / 900 (dark: 950 / 300) |
| `not_suitable` | Not recommended | rose 50 / 800 (dark: 950 / 300) |

A missing verdict renders as For review. Never colour a verdict anywhere else by hand; call
`fitLabel()` and `fitChipClass()`.

## Typography

- **Interface:** Inter (400–800) from Google Fonts, falling back to the system sans.
  `font-display` is also Inter and is used for the app name.
- **Code and labels:** JetBrains Mono for JSON, IDs and the `.eyebrow` label.
- **Scale:** body `text-sm` in panels and forms, `text-xs` for meta and footers,
  `text-2xl` bold for the app name and page titles.
- **Small caps labels:** `.eyebrow` (mono, 11px, bold, wide tracking, indigo) above a
  section; `.field-label` (11px, extra bold, uppercase, slate) above a form field.

## Shape, spacing and layout

- **Radius:** `rounded-xl` for cards and callouts, `rounded-2xl` for `.panel`,
  `rounded-lg` for fields and buttons, `rounded-full` for chips and pills.
- **Motion:** colour transitions of 150ms; nothing moves position except the progress bar.
- **Shadow:** `shadow-sm` on in-page surfaces; depth comes from borders, not shadows.
  Only floating layers (menus, suggestion lists, the dialog, the snackbar) use
  `shadow-lg`/`shadow-xl`. Cards show hover with an indigo border, not a bigger shadow.
- **Page shell** ([App.vue](../frontend/src/App.vue)): a "Skip to content" link, then a
  full-width header bar (white or slate-900, bottom border) holding the brand mark (indigo
  tile with a briefcase icon) and app name, Settings and the theme toggle (icon only below
  `sm`). Content is centred, `max-w-[1600px]`, `px-4` (`sm:px-8`); footer with the privacy link.
- **Upload page:** intro and the saved-resume callout on the left, the upload panel on the
  right (`lg:` two columns, stacked below).
- **Reading width:** long text uses `max-w-prose`; documents use `max-w-[50rem]`.
- **Breakpoints:** mobile first, mostly `sm:` with some `md:` and `lg:`. Every page must
  work at 320px wide (`body` has `min-w-[320px]`) with no horizontal scroll.

## Shared primitives (`style.css`)

| Class | Use |
| --- | --- |
| `.panel` | The main content surface: white or slate-900, border, `rounded-2xl`, padding grows by breakpoint |
| `.chip` | A read-only tag (indigo tint, `rounded-full`); matches `ChipInput` chips |
| `.eyebrow` | The small mono label above a section heading |
| `.field-label` / `.field` | Form label and input, select or textarea; indigo focus border with an indigo ring |
| `.btn-primary` | One main action per view: indigo fill, white bold text, at least 44px tall |
| `.btn-secondary` | Every other action: outlined, indigo tint on hover, at least 44px tall |
| `.progress-indeterminate` | A sliding fill for progress with no known end |

## Components

| Component | Purpose |
| --- | --- |
| `Tabs` | Segmented tab strip with roving focus; job details and Settings use it |
| `EmptyState` / `ErrorState` | A titled message with an optional recovery action; use them instead of bare text |
| `AppSnackbar` | Short confirmations (saved, copied, dismissed); one at a time |
| `DismissJobDialog` | The one modal: dismiss a job with an optional reason |
| `ApplicationStepper` | Upload → review → search → results as a segmented bar: indigo for done and current, rose for failed, amber for paused; unavailable steps are disabled |
| `UploadZone`, `UploadCheck` | PDF picker with drag and drop, then the resume check result |
| `ChipInput`, `LocationInput` | List editing with suggestions and keyboard selection |
| `JobDashboard`, `JobCard`, `JobActions` | Results grid and table views, filters, sorting, paging; one card per job (logo, title, company and actions menu, then the verdict chip, then location, dates and source); Save, Dismiss, Applied |
| `EvaluationEvidence` | Per-model requirement verdicts with quotes, sorted not met → partial → unknown → met |
| `JobDescription`, `PostingText` | The posting rendered from plain text into headings, lists and paragraphs |
| `TailoredResume` + `ResumeSheet`, `CoverLetter` + `LetterSheet` | Generate, preview, copy and print a document for one job |
| `CompanyLogo`, `DateAdded`, `ThemeToggle` | Small display helpers |
| `JsonBlock`, `LatencyPanel`, `PostScoreBreakdown`, `RankedJobs` | The `/eval` playground only |

## Pages

| Route | View | Contents |
| --- | --- | --- |
| `/` | `UploadView` | Upload a PDF, or continue with a saved resume |
| `/profiles` | `ProfilesView` | Saved resumes |
| `/run/:id`, `/run/:id/results` | `RunView` | Profile review and preferences, then live results |
| `/run/:id/job` | `JobDetailView` | Overview, Job description, Evaluation evidence, Tailored resume, Cover letter tabs (`section` query parameter) |
| `/settings/keys`, `/settings/cache` | `SettingsView` | API keys and local caches |
| `/privacy` | `PrivacyView` | Where data goes and how long it stays |
| `/eval` | `EvalView` | Pipeline playground for running one stage |

Results page, filters and sort survive a trip to job details; deep links and reloads must
keep working.

## Scores and verdicts

- Scores are shown out of 10 with one decimal for the job's average (`8.4/10`) and as a
  whole number per model.
- The verdict chip always sits next to the score. Until every model has finished, a job
  shows For review.
- Postings are always labelled unverified. "Date added" is when the job entered the
  workspace, not when it was posted.

## Documents (tailored resume and cover letter)

The resume and letter are printed to PDF, so they follow document rules rather than app rules:

- White paper and near-black text (`#111`) in **both** themes.
- Arial (Helvetica fallback); about 10.5–11pt in print.
- Resume: one column in reading order, bold capitalised section headings over a thin rule,
  no tables, icons, images or multi-column grids, so applicant tracking systems can read it.
- Letter: same header as the resume (large bold name, one contact line, thin rule), then
  date, recipient, bold subject, greeting, paragraphs, sign-off and the name with space to sign.
- Printing shows only the document: the page adds `printing-resume` or `printing-letter`
  to `<html>` and a teleported print copy is the only thing visible.
- Warnings (unverified lines, missing requirements, research sources) appear above the
  preview and are `print:hidden`; they never go into the document.

## Theme

- Light and dark, chosen with `ThemeToggle`, stored in the browser and applied as the `dark`
  class and `color-scheme` on `<html>`.
- Every colour utility needs its `dark:` pair. Check both themes before shipping.

## Accessibility

- Focus: a 3px indigo outline with a 3px offset on buttons, links and `role="button"`.
- Landmarks: `<header>`, `<nav aria-label="Main navigation">`, `<main id="main">`, `<footer>`;
  regions and asides carry an `aria-label`.
- Status text uses `role="status"`; errors use `ErrorState`.
- External links open in a new tab with `rel="noopener noreferrer"`.
- `prefers-reduced-motion` turns off all animations and transitions.
- Forced-colours mode restores the native select arrow.
- Text meets contrast in both themes; slate-600 (light) and slate-300 (dark) are the
  lightest text colours allowed on surfaces.

## Changing the UI

1. Use the colours, primitives and components above before adding new ones.
2. Add a new shared class to `style.css` only when three or more places need it.
3. Keep verdict colours in `fitCategory.ts` and document styles in the sheet components.
4. Check light, dark, 320px wide, keyboard only, and print (for documents).
5. Update this file when a rule here changes.
