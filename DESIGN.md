# CINEMATIC — Premium Film Discovery Platform
## Design System & UI Implementation Specification

**Document type:** `DESIGN.md`  
**Version:** 1.0  
**Status:** Implementation-ready design direction  
**Product category:** Film discovery, movie catalogue, and editorial cinema platform

---

## 1. Product vision

Build a premium film-discovery experience that feels like a carefully art-directed cinema publication combined with a modern streaming catalogue.

The interface should combine:

- The cinematic imagery and effortless browsing of a streaming service.
- The editorial clarity and film-focused detail of a cinema journal.
- The restraint, typography, and precision of a premium consumer product.

This is an original design direction. Do not reproduce the exact layout, branding, assets, or distinctive interface of Netflix, Apple TV, Letterboxd, IMDb, or another existing product.

### Product principles

1. **Cinema first:** artwork, photography, and film identity lead the experience.
2. **Editorial hierarchy:** every screen has a clear focal point and readable information hierarchy.
3. **Quiet confidence:** use deliberate spacing and restrained decoration rather than visual noise.
4. **Fast discovery:** users can browse, search, filter, and understand a film without friction.
5. **Consistent craft:** every component should feel part of one coherent product.
6. **Real content:** use authentic film metadata and legally usable artwork; never fabricate reviews, ratings, cast, or availability.

### Primary experience

The default experience is a film discovery catalogue, not a video player. Do not imply that films can be streamed unless playback rights and a real playback implementation exist.

---

## 2. Art direction

### Visual concept: “A private cinema journal”

The overall atmosphere is dark, atmospheric, refined, and immersive. The interface should feel like entering a modern screening room, not opening a generic admin dashboard.

Use:
- Deep charcoal backgrounds rather than absolute black everywhere.
- Large cinematic stills with controlled gradients for text legibility.
- Poster artwork with consistent aspect ratios.
- Fine borders and subtle surface separation.
- Strong typographic hierarchy.
- Restrained accent colour, used for active states and meaningful actions.

Avoid:
- Excessive glassmorphism.
- Neon gradients across large areas.
- Glowing borders around every card.
- Huge rounded pills for every control.
- Dense dashboard-like grids.
- Unnecessary decorative icons.
- Random gradients behind movie posters.
- Overuse of blur, shadows, and animation.
- Generic “AI-generated SaaS” styling.

### Mood keywords

`cinematic` · `editorial` · `premium` · `immersive` · `restrained` · `modern` · `considered`

---

## 3. Design tokens

Use CSS variables or the project's equivalent token system. Do not scatter raw colour values throughout components.

### Colour palette

| Token | Value | Usage |
|---|---:|---|
| `--color-bg` | `#090A0D` | Main page background |
| `--color-bg-elevated` | `#101217` | Raised sections |
| `--color-surface` | `#151820` | Cards and panels |
| `--color-surface-hover` | `#1B1F29` | Hovered surfaces |
| `--color-surface-strong` | `#222733` | Strong contrast surfaces |
| `--color-border` | `rgba(255,255,255,.09)` | Default separators |
| `--color-border-strong` | `rgba(255,255,255,.16)` | Emphasised separators |
| `--color-text` | `#F4F3F0` | Primary text |
| `--color-text-secondary` | `#A4A6AF` | Secondary text |
| `--color-text-muted` | `#737782` | Metadata and hints |
| `--color-accent` | `#C6A46A` | Warm cinematic accent |
| `--color-accent-hover` | `#D7B982` | Accent hover |
| `--color-accent-contrast` | `#17130D` | Text on accent |
| `--color-success` | `#83B69A` | Success states |
| `--color-danger` | `#D47C7C` | Error states |

The accent is a muted champagne/film-reel gold. Use it sparingly. It must not turn the interface into a gold luxury cliché.

### Typography

Preferred type pairing:
- **Display/headings:** `DM Sans`, `Manrope`, or the closest locally available modern grotesk.
- **Body/UI:** `Inter` or system sans-serif.
- **Optional editorial accent:** a restrained serif such as `DM Serif Display` for selected editorial titles only.

Use locally hosted fonts where possible. Include sensible fallbacks.

Typography rules:
- Page titles: 36–56 px desktop, 30–38 px mobile.
- Section titles: 22–28 px desktop, 20–24 px mobile.
- Card titles: 14–16 px.
- Body: 14–16 px, line-height 1.5–1.65.
- Metadata: 11–13 px, with adequate contrast.
- Avoid excessive letter spacing in paragraphs.
- Use uppercase labels only for short metadata or section eyebrows.

### Spacing scale

Use a consistent 4 px base scale:

`4, 8, 12, 16, 20, 24, 32, 40, 48, 64, 80, 96`

Typical layout:
- Main desktop content max width: 1440 px.
- Main horizontal padding: 64 px desktop, 32 px tablet, 20 px mobile.
- Section vertical spacing: 52–72 px desktop, 36–48 px mobile.
- Card gaps: 16–22 px.
- Compact control gaps: 8–12 px.

### Radius and elevation

- Small controls: 8 px.
- Standard cards: 10–12 px.
- Large feature panels: 14–18 px.
- Avoid pill-shaped cards unless the component is genuinely a compact chip.
- Use subtle shadows only when needed to separate layers.
- Prefer borders and tonal contrast over heavy shadows.

---

## 4. Layout and responsive system

Use a responsive 12-column grid on desktop where appropriate.

### Breakpoints

| Name | Width | Behaviour |
|---|---:|---|
| Mobile | `< 640px` | Single-column layouts, compact navigation |
| Tablet | `640–1023px` | Flexible grids, reduced spacing |
| Desktop | `1024–1439px` | Full navigation and multi-column catalogue |
| Wide | `>= 1440px` | Wider content, controlled maximum width |

Do not simply shrink desktop layouts. Recompose them for mobile.

### Global shell

- Main background fills the viewport.
- Header is consistent across all main pages.
- Content aligns to a shared horizontal container.
- Footer is quiet and secondary.
- Avoid horizontal page overflow at every breakpoint.
- Use a consistent z-index scale for header, menus, overlays, and dialogs.

Suggested z-index tokens:
- Base: `0`
- Sticky content: `10`
- Header: `20`
- Dropdowns/popovers: `30`
- Backdrop: `40`
- Dialogs: `50`
- Toasts: `60`

---

## 5. Navigation

### Desktop header

Create a refined horizontal header:
- Brand/wordmark on the left.
- Main navigation near the left or centre.
- Search action and profile/favourites controls on the right, if those features exist.
- Height around 72–80 px.
- Subtle bottom border or transparent background over the hero.
- When the page scrolls, transition to a near-opaque dark surface.

Navigation labels should be concise. Example structure:
- Discover
- Films
- Genres
- Watchlist (only if implemented)

### Mobile header

- Compact brand mark.
- Search action remains easy to reach.
- Use a menu button for secondary navigation.
- Do not squeeze all desktop navigation items into the mobile header.
- Ensure menu items have large enough touch targets.

### Interaction

- Clear active navigation state.
- Keyboard focus must be visible.
- Dropdowns close on Escape and outside interaction.
- Do not use hover as the only way to reveal essential navigation.

---

## 6. Home / discovery page

The home page should feel curated, not like an endless wall of identical cards.

### 6.1 Featured hero

A single featured film or editorial collection anchors the page.

**Desktop composition:**
- Wide landscape image, ideally 16:9 or wider.
- Approximate height: 520–680 px depending on viewport.
- Text content aligned toward the lower-left or left third.
- Use a carefully layered dark gradient from the text side and bottom.
- Keep the main title large and readable.
- Metadata sits below the title in a compact row.
- Primary action: “View film” or equivalent.
- Secondary action: “Add to watchlist” only if implemented.

**Hero content hierarchy:**
1. Small eyebrow such as `FEATURED FILM`.
2. Film title.
3. Short synopsis, limited to 2–3 lines.
4. Release year, runtime, genres, and verified rating where available.
5. Actions.

**Hero behaviour:**
- Avoid auto-rotating carousels by default.
- If a carousel is required, provide visible controls, pause behaviour, and reduced-motion support.
- Image transitions should be subtle and should not cause layout shifts.
- On mobile, use a shorter image crop and place text in a readable lower panel if needed.

### 6.2 Curated content sections

Possible sections:
- Trending now
- Critically acclaimed
- Recently added
- Hidden gems
- By genre
- Coming soon

Only show sections supported by the product's actual data. Do not display empty or fabricated categories.

Each section:
- Has a clear title.
- May include a short editorial description.
- Has a “View all” link when a destination exists.
- Uses consistent poster dimensions.
- Has controlled spacing above and below.

### 6.3 Movie poster cards

Poster cards are the core catalogue component.

**Aspect ratio:** 2:3.  
**Image:** object-fit cover.  
**Default:** clean poster, no heavy frame.  
**Radius:** 8–10 px.

Under each poster:
- Film title.
- Year and optional verified rating.
- Optional small genre label where useful.

Hover/focus behaviour:
- Scale image very slightly (around 1.02–1.04).
- Reveal a subtle dark overlay only if it improves discoverability.
- Show a concise action or detail affordance.
- Do not make the entire card jump or grow in a way that disrupts the grid.
- Keyboard focus must provide equivalent access to hover information.

Card requirements:
- Keep title and metadata readable.
- Preserve poster aspect ratio while loading.
- Use a consistent fallback when artwork is missing.
- Never stretch or distort poster images.

### 6.4 Horizontal rails

Use horizontal rails only where they improve browsing.

- Desktop: 5–7 visible cards depending on available width.
- Tablet: 3–5 cards.
- Mobile: 2–2.5 cards with natural horizontal scrolling.
- Provide accessible previous/next controls when appropriate.
- Use scroll snapping carefully on touch devices.
- Hide scrollbars only if the interaction remains discoverable.
- Do not nest multiple horizontal scrolling areas unnecessarily.

---

## 7. Catalogue and search pages

### Catalogue layout

- Page title and short introduction.
- Search field when relevant.
- Filter and sort controls in a compact toolbar.
- Responsive poster grid.
- Result count only when backed by actual data.
- Pagination or “Load more” with a clear loading state.

### Grid behaviour

Suggested columns:
- Wide desktop: 6–7.
- Desktop: 5–6.
- Tablet: 3–4.
- Mobile: 2.

Keep poster widths consistent within each row. Avoid uneven masonry layouts for the main film catalogue.

### Filters

Possible filters:
- Genre
- Release year
- Rating
- Language
- Sort by

Only include filters supported by the underlying data.

Filter UI:
- Use compact select controls or a clearly structured filter panel.
- Show selected filters visibly.
- Provide a clear reset action.
- On mobile, filters may open in a bottom sheet or full-screen panel.
- Do not use tiny controls or ambiguous icon-only filters.

### Search

- Search should have a clear empty, loading, results, and no-results state.
- Debounce network-backed queries.
- Preserve the search query when navigating back where practical.
- Highlight matching terms only when it improves readability.
- Provide a useful empty state, not a blank screen.
- Search must work with keyboard submission and screen readers.

---

## 8. Film detail page

The film detail page should feel editorial and immersive, with a strong information hierarchy.

### 8.1 Backdrop area

- Large landscape backdrop across the top.
- Dark gradient overlay to preserve text contrast.
- Poster artwork positioned beside or slightly overlapping the information area on desktop.
- On mobile, stack poster and details vertically.
- Do not place long paragraphs directly over busy imagery.

### 8.2 Information hierarchy

Display only verified fields:
1. Film title.
2. Original title, if available and useful.
3. Release year.
4. Runtime.
5. Genres.
6. Age classification, if available.
7. Verified rating and its source.
8. Synopsis.
9. Director.
10. Main cast.
11. Production details, where relevant.

Do not invent ratings or present an unlabelled score as universal. Always make the rating source clear.

### 8.3 Detail page actions

Possible actions:
- Add/remove from watchlist.
- Share.
- Open trailer, if a legitimate trailer URL exists.
- Return to catalogue.

Buttons must perform real actions. Do not render non-functional controls.

### 8.4 Cast and related films

- Cast portraits use consistent circular or portrait crops.
- Names and roles are readable.
- Related films use the standard poster card.
- Avoid presenting speculative recommendations as factual relationships.

---

## 9. Editorial and genre pages

Genre pages should have a distinct but consistent editorial header.

- Genre title.
- Short description only when editorial copy is available.
- Optional representative backdrop.
- Film grid with the standard catalogue controls.

Editorial collections may use larger feature cards, but must retain the same typography, colours, spacing, and interaction patterns as the rest of the product.

---

## 10. Buttons and controls

### Primary button

- Filled accent background.
- Dark readable text.
- Medium weight.
- 44–48 px height.
- 8–10 px radius.
- Clear hover, active, focus, disabled, and loading states.

### Secondary button

- Dark or transparent surface.
- Subtle border.
- Light text.
- Same sizing as primary buttons.

### Tertiary action

- Text or icon with a clear accessible label.
- Use for low-priority actions only.

### Icon buttons

- Minimum 40 × 40 px interactive area; aim for 44 × 44 px on touch.
- Use recognisable icons.
- Provide tooltips where helpful.
- Always include an accessible name.
- Do not use an icon alone when the action is ambiguous.

---

## 11. Motion design

Motion should make the product feel polished and responsive, not slow or theatrical.

### Motion principles

- Short transitions for controls.
- Slightly longer transitions for page-level changes.
- Use easing that feels natural.
- Animate opacity and transform where possible.
- Avoid animating layout properties when it causes reflow.
- Never delay access to content for decorative animation.

### Suggested timings

| Interaction | Duration |
|---|---:|
| Button hover/press | 120–180 ms |
| Card hover | 180–240 ms |
| Dropdown | 140–200 ms |
| Dialog | 180–240 ms |
| Section entrance | 280–420 ms |
| Page transition | 180–280 ms |

Suggested easing:
- Standard: `cubic-bezier(0.2, 0.8, 0.2, 1)`
- Enter: `cubic-bezier(0.16, 1, 0.3, 1)`
- Exit: `cubic-bezier(0.4, 0, 1, 1)`

### Reduced motion

Respect `prefers-reduced-motion: reduce`.
- Remove non-essential movement.
- Disable parallax and auto-advancing content.
- Replace large transitions with immediate or minimal opacity changes.
- Functionality must remain identical.

---

## 12. Imagery and media handling

Film imagery is a core part of the product's identity.

### Asset rules

- Use authentic, high-quality, legally usable poster and backdrop assets.
- Prefer consistent image sources and predictable dimensions.
- Do not use random stock photos as substitutes for film artwork.
- Do not use AI-generated artwork to impersonate official film posters.
- Do not imply an image is official when its provenance is unknown.
- Keep image credits or attribution where the licence requires it.

### Image treatment

- Poster: 2:3.
- Backdrop: 16:9 or wider.
- Cast portrait: consistent portrait crop.
- Use `object-fit: cover`.
- Add gradients only where needed for text contrast.
- Do not apply a global colour filter that obscures original artwork.

### Loading and failure states

- Reserve image dimensions to prevent layout shift.
- Use a neutral placeholder that matches the dark theme.
- Lazy-load below-the-fold images.
- Prioritise the hero image.
- Provide a graceful fallback when an image fails.
- Avoid showing broken-image icons.

---

## 13. States and feedback

Every data-driven component must account for its full lifecycle.

Required states:
- Loading.
- Loaded.
- Empty.
- Error.
- Disabled, where relevant.
- Offline, where relevant.

### Skeletons

- Match the dimensions of the final content.
- Use subtle tonal contrast.
- Avoid excessive shimmer.
- Respect reduced motion.

### Empty states

Use concise, useful language and a next step where possible.

Examples:
- “No films found” with a clear filter reset action.
- “Your watchlist is empty” with a link to discover films.
- “No results for this search” with suggestions to broaden the query.

### Error states

- Explain what failed in plain language.
- Offer retry when retry is possible.
- Do not expose stack traces or internal API errors to users.

### Feedback

- Confirm successful watchlist changes.
- Make loading actions visibly pending.
- Prevent accidental duplicate submissions.
- Use accessible live announcements for important asynchronous feedback.

---

## 14. Accessibility requirements

Target WCAG 2.2 AA where practical.

- Semantic HTML and correct heading order.
- Full keyboard navigation.
- Visible focus indicators.
- Sufficient contrast for text and controls.
- Labels for all form fields.
- Accessible names for icon-only controls.
- Alt text for meaningful images; decorative images should have empty alt text.
- Do not communicate state through colour alone.
- Dialogs must manage focus correctly and close with Escape when appropriate.
- Touch targets should be comfortably sized.
- Respect reduced-motion preferences.
- Ensure text remains usable at 200% zoom.

---

## 15. Responsive behaviour

### Mobile

- Two-column poster grid by default.
- Compact header with accessible menu.
- Hero content must remain readable without relying on hover.
- Filters open in a mobile-friendly panel.
- Buttons and controls have touch-friendly targets.
- Avoid tiny metadata and overcrowded card footers.
- Horizontal rails should support natural touch scrolling.

### Tablet

- Three or four poster columns depending on width.
- Keep header spacing balanced.
- Avoid stretching cards excessively.
- Use a compact filter toolbar.

### Desktop

- Use the available width without making text lines excessively long.
- Maintain a clear content max width.
- Show full navigation.
- Use hover enhancements without hiding essential actions.
- Keep the hero visually dominant but not so tall that catalogue content disappears below the fold.

---

## 16. Content and data integrity

The design must not disguise missing product functionality.

- Do not fabricate films, release dates, ratings, cast, reviews, trailers, streaming providers, or availability.
- Clearly identify the source of ratings and external metadata.
- If a field is unavailable, omit it or show a deliberate unavailable state.
- Do not show “Play” or “Watch now” unless playback is genuinely available and authorised.
- Use accurate loading and error messages.
- External links should be clearly identified and safe to open.
- Ensure the UI handles long titles, missing artwork, multiple genres, and unknown runtimes.

---

## 17. Technical implementation guidance

Adapt these recommendations to the existing stack. Do not replace the project's framework or architecture just to match this document.

### Component architecture

Build reusable components for:
- `AppHeader`
- `MobileNavigation`
- `FeaturedHero`
- `SectionHeader`
- `MoviePosterCard`
- `MovieRail`
- `MovieGrid`
- `SearchBar`
- `FilterBar`
- `FilterPanel`
- `RatingDisplay`
- `MovieMetadata`
- `CastList`
- `EmptyState`
- `ErrorState`
- `LoadingSkeleton`
- `AppFooter`

Keep components focused. Avoid one enormous page component containing all markup, state, and styling.

### Styling

- Centralise design tokens.
- Use a consistent spacing and typography system.
- Prefer component variants over duplicated CSS.
- Avoid arbitrary one-off values unless the design genuinely requires them.
- Use responsive layout primitives rather than fixed widths.
- Keep styles scoped and maintainable.

### Performance

- Optimise and appropriately size images.
- Lazy-load non-critical imagery.
- Avoid shipping unnecessary animation libraries.
- Avoid layout shifts.
- Keep interactions responsive.
- Use pagination or incremental loading for large catalogues.
- Do not render huge catalogues into the DOM at once.

### Quality

- No horizontal overflow.
- No broken image states.
- No inaccessible controls.
- No dead buttons or fake links.
- No inconsistent poster ratios.
- No placeholder text left in the final UI.
- No console errors caused by the implementation.
- No major visual differences between pages that should share components.

---

## 18. Design acceptance checklist

Before considering the interface complete, verify each item:

### Visual quality
- [ ] The page feels like a premium cinema product, not a generic dashboard.
- [ ] The hero has a clear focal point and readable text.
- [ ] Poster artwork uses consistent dimensions.
- [ ] Typography hierarchy is obvious.
- [ ] Spacing is consistent.
- [ ] Accent colour is restrained.
- [ ] Cards, buttons, and controls share a coherent visual language.

### Interaction
- [ ] Navigation works.
- [ ] Search works.
- [ ] Filters work and can be reset.
- [ ] Movie cards navigate to the correct detail page.
- [ ] Watchlist actions work if present.
- [ ] Loading, empty, and error states are implemented.
- [ ] Keyboard interaction works.

### Responsive
- [ ] Mobile layout is intentionally composed.
- [ ] Tablet layout is balanced.
- [ ] Desktop content uses width effectively.
- [ ] No horizontal overflow at tested widths.
- [ ] Touch targets are usable.

### Accessibility and performance
- [ ] Focus states are visible.
- [ ] Contrast is adequate.
- [ ] Reduced motion is respected.
- [ ] Images reserve space and lazy-load appropriately.
- [ ] No significant layout shifts.
- [ ] No console errors or dead controls.

---

## 19. Final instruction to the implementation agent

Treat this document as the visual source of truth for the product.

Before implementing:
1. Inspect the existing repository, framework, routing, components, and current functionality.
2. Identify which features are real and which are not yet implemented.
3. Preserve working functionality and existing architectural decisions.
4. Map the existing pages and components to this design system.
5. Implement the design consistently rather than styling each page independently.

During implementation:
- Prioritise the home/discovery page, catalogue, and film detail page.
- Build shared components before duplicating patterns.
- Use real data and real asset URLs supplied by the project.
- Do not invent backend functionality.
- Do not silently remove existing features.
- Keep the code maintainable and responsive.

After implementation:
1. Run the project's available lint, type-check, and build commands.
2. Fix issues introduced by the changes.
3. Test the main user flows at mobile, tablet, and desktop sizes.
4. Check keyboard navigation and reduced-motion behaviour.
5. Report what was implemented, what was tested, and any remaining limitations.

**The final result should feel art-directed, cinematic, coherent, fast, and production-minded. Every visual decision must serve film discovery and usability.**
