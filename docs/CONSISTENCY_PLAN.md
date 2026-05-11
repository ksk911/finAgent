# Website Consistency Plan

> Goal: Make all pages at captwist.in feel like one cohesive product.
> Source of truth for design: `src/ui/new-landing.html` (dark hero, emerald accents, Tailwind, Inter font)

## Current State

| Page | Header | Footer | Favicon | Tailwind | Mobile | Brand |
|------|--------|--------|---------|----------|--------|-------|
| new-landing.html | ❌ None | ✅ Minimal | ❌ Missing | ✅ | ✅ | ✅ Arth |
| app.html | ✅ Custom | ❌ None | ✅ SVG | ✅ | ✅ | ✅ Arth |
| waitlist.html | ⚠️ Own style | ❌ None | ❌ Missing | ❌ | ⚠️ Basic | ⚠️ Teal/Gold |
| about.html | ✅ Nav bar | ⚠️ Minimal | ✅ SVG | ✅ | ✅ | ✅ Arth |
| privacy.html | ❌ None | ❌ None | ❌ Missing | ❌ | ❌ | ✅ Arth |
| terms.html | ❌ None | ❌ None | ❌ Missing | ❌ | ❌ | ✅ Arth |

## Design Decisions

1. **Brand**: Arth (not FinAgent). Tagline: "Your Wealth Companion"
2. **Colors**: Emerald-500 primary (#10b981), gray-900 dark, gray-50 backgrounds
3. **Font**: Inter via theme.css
4. **Framework**: Tailwind CDN + theme.css for CSS variables
5. **Favicon**: Use `logo.png` (generate proper favicon from it)
6. **Header pattern**: Logo (logo.png) + "Arth" text + nav links (Home, About, Blog) + Sign in / User avatar
7. **Footer pattern**: "Arth · Made in India 🇮🇳" + links (About, Blog, Privacy, Terms, GitHub)
8. **Disclaimer**: Move all financial disclaimers to a dedicated `/disclaimer` page, link from footer

---

## Tasks

### Task 1: Create shared header/footer components
**Files**: `src/ui/components/header.html`, `src/ui/components/footer.html` (as JS-injected partials)

Since these are static HTML files served by FastAPI (no templating engine), create a `src/ui/common-ui.js` that injects consistent header and footer into any page that includes it.

**Header spec:**
- Logo (logo.png, 36px height) + "Arth" + subtitle "Your Wealth Companion"
- Nav: Home, About, Blog (on non-app pages)
- Right side: Sign in button (if not authenticated) or user avatar
- Sticky, white bg, border-bottom
- Mobile: hamburger menu or simplified

**Footer spec:**
- Left: "Arth · Made in India 🇮🇳"
- Right: About, Blog, Privacy, Terms, GitHub
- Bottom: "Arth is not a financial advisor. All insights are informational only."
- Gray-50 bg, border-top

**Acceptance criteria:**
- [ ] Header renders consistently on: landing, about, waitlist, privacy, terms
- [ ] Footer renders consistently on all non-app pages
- [ ] app.html keeps its own header (it has upload/clear/user controls) but gets the footer
- [ ] Mobile responsive (collapses gracefully)

---

### Task 2: Add favicon using logo.png
**Files**: All HTML files in `src/ui/`

- Generate a favicon.ico and apple-touch-icon from `src/ui/logo.png`
- Add `<link rel="icon" href="/static/logo.png">` to all pages that lack it
- Remove the inline SVG favicon from `app.html` and `about.html` (replace with logo.png reference)

**Acceptance criteria:**
- [ ] All pages show the Arth logo as browser tab icon
- [ ] Works on Chrome, Safari, Firefox
- [ ] Apple touch icon works for "Add to Home Screen"

---

### Task 3: Rebuild waitlist.html to match landing page design
**Files**: `src/ui/waitlist.html`

Current state: Uses its own CSS with teal/gold colors, no Tailwind, feels like a different product.

**Redesign spec:**
- Use Tailwind + theme.css (same as new-landing.html)
- Dark gradient hero section (matching landing page)
- Emerald accent color (not teal/gold)
- Include shared header/footer
- Keep functionality: invite code input, sign out, redirect logic
- Add: "What Arth does" section styled consistently
- Mobile-first layout

**Acceptance criteria:**
- [ ] Visual continuity from landing → sign in → waitlist (no jarring transition)
- [ ] Invite code flow still works
- [ ] Responsive on mobile
- [ ] Uses shared header/footer from Task 1

---

### Task 4: Add header/footer + mobile styles to legal pages
**Files**: `src/ui/privacy.html`, `src/ui/terms.html`

- Add Tailwind CDN
- Include shared header/footer (from Task 1)
- Add favicon
- Add responsive styles (currently none)
- Increase container to max-width 800px (match other pages)
- Style links with emerald color (currently uses --primary-dark green which is fine, but ensure consistency)

**Acceptance criteria:**
- [ ] User can navigate back to home from privacy/terms
- [ ] Footer with links to other pages
- [ ] Readable on mobile (proper padding, font sizes)
- [ ] Favicon present

---

### Task 5: Create disclaimer page
**Files**: `src/ui/disclaimer.html` (new)

Consolidate all financial disclaimers into one page:
- "Arth is not a registered financial advisor"
- "All insights are informational only"
- "Consult a qualified professional before acting"
- "Our hypothesis" section explaining what Arth aims to be
- "What Arth is NOT" section

**Acceptance criteria:**
- [ ] Linked from footer on all pages
- [ ] Uses shared header/footer
- [ ] Clear, honest, builds trust
- [ ] Mobile responsive

---

### Task 6: Align about.html header with shared component
**Files**: `src/ui/about.html`

Currently has its own header implementation. Replace with the shared header from Task 1 so it stays in sync.

**Acceptance criteria:**
- [ ] Uses same header as other pages
- [ ] Nav highlights "About" as active
- [ ] No visual regression in page content

---

### Task 7: Mobile responsiveness audit on app.html
**Files**: `src/ui/app.html`

The app page is already fairly responsive, but needs a focused audit:
- Profile tab: form fields on very small screens (320px)
- Goals tab: goal cards on narrow screens
- Fund table: horizontal scroll works but column widths may be too tight
- Chat widget: already handles mobile well (full-screen takeover)
- Tab bar: text may truncate on very small screens

**Acceptance criteria:**
- [ ] All tabs usable on 320px width (iPhone SE)
- [ ] No horizontal overflow on any tab
- [ ] Touch targets are at least 44px
- [ ] Forms are usable with mobile keyboard open

---

### Task 8: Deprecate or redirect website/ folder
**Files**: `website/` directory

The `website/` folder is the old GitHub Pages site with "FinAgent" branding. Options:
1. **Redirect**: If GitHub Pages is still active, add a redirect to captwist.in
2. **Archive**: Rename to `website-archive/` and stop maintaining
3. **Update**: Bring it in line with Arth branding (lower priority)

**Recommendation**: Option 1 — add a simple redirect in `website/index.html` to `https://captwist.in` and stop maintaining the rest.

**Acceptance criteria:**
- [ ] No user lands on the old "FinAgent" branded pages
- [ ] GitHub Pages either redirects or is disabled

---

### Task 9: UX flow continuity check
**Files**: Multiple

After Tasks 1-6 are done, verify the full user journey:
1. Land on `/` (new-landing.html) → consistent header/footer
2. Click "Get Early Access" → Google sign-in overlay
3. After sign-in → redirect to `/waitlist` (if gated) or `/app`
4. Waitlist page → same look and feel, invite code works
5. After access → `/app` loads with its own header but same brand feel
6. Navigate to About, Privacy, Terms → all feel like the same product
7. Sign out → back to landing

**Acceptance criteria:**
- [ ] No page feels like a "different website"
- [ ] Brand colors, fonts, spacing are consistent throughout
- [ ] Navigation is always available (user is never stranded)
- [ ] Mobile flow works end-to-end

---

## Execution Order

```
Task 1 (shared header/footer) ← foundation, do first
  ↓
Task 2 (favicon) ← quick win, parallel with Task 1
  ↓
Task 3 (waitlist rebuild) ← depends on Task 1
Task 4 (legal pages) ← depends on Task 1
Task 5 (disclaimer page) ← depends on Task 1
Task 6 (about.html align) ← depends on Task 1
  ↓
Task 7 (mobile audit on app.html) ← independent
Task 8 (deprecate website/) ← independent
  ↓
Task 9 (full flow verification) ← after all above
```

## Out of Scope (for now)
- Scenario pages in `website/` — these are marketing content for the old site
- Blog system (`blog-template.html`, `blogs.json`) — separate effort
- `reddit-tool.html` — separate feature page
- Dark mode — future enhancement
- SEO / Open Graph meta tags — separate task after consistency is achieved
