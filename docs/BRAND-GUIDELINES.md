# VEENAKSHARA — Brand Guidelines

**Status:** Authoritative brand reference. **Owner:** Product Owner (Amit Kadia). **Approved:** 10 December 2026 (`BRAND-001`; implementation accepted by the Product Owner the same day). Changes to the name, logo or colours need Product Owner approval.

## 1. Product name

| Use | Spelling |
|---|---|
| Official product name | **VEENAKSHARA** |
| Mixed case (running text, where capitals would shout) | Veenakshara |
| Devanagari | वीणाक्षर |
| Gujarati | વીણાક્ષર |
| Product category | School Management ERP |
| Owning company | AMANEX Tech Services LLP |

- The name is inspired by *Veena* and *Akshara* and stands for knowledge, creativity and learning, with cultural inspiration from Goddess Saraswati. Do not add religious illustration to the identity.
- In the application, use **VEENAKSHARA** (uppercase) for the product identity and in browser titles.
- The descriptive phrase **"VEENAKSHARA — School Management ERP"** may be used in browser metadata and documentation. It is **not** a tagline and is never placed beneath the logo. No tagline has been approved.
- The name does not rename technical identifiers. The repository (`D:\School-ERP`), Python packages, API paths, cookie names, environment variables, database, table and column names, Docker names, migration IDs, permission codes and activity IDs keep their existing names.

## 2. Logo

The approved logo is a bilingual composition: a stylized veena, a fountain-pen nib, an open book and a small lotus in navy, purple and golden yellow, with the **VEENAKSHARA** English wordmark, the **वीणाक्षर** Devanagari wordmark and ornamental flourishes.

### Master artwork — `web/public/brand/`

| File | Role |
|---|---|
| `veenakshara-original.png` (1254 × 1254, white background) | **Visual reference** for the approved artwork. Never overwritten. |
| `veenakshara-logo.svg` | Approved vector master of the full logo (paths only; no embedded raster, script or external reference). |
| `veenakshara-4096.png`, `-2048.png`, `-1024.png`, `-512.png` | Transparent raster exports of the full logo. |
| `veenakshara-1024.webp`, `-512.webp` | Transparent WebP exports of the full logo. |
| `veenakshara-emblem.svg` | **Derived (BRAND-001):** the emblem alone, made from the logo's own vector paths (only the viewBox changes). |

Derived application icons in `web/src/app/`: `icon.svg` (the emblem in a square viewBox), `favicon.ico` (16/32/48 px) and `apple-icon.png` (180 px, white background), all rendered from the emblem.

### Redesign is not permitted

Do not redraw, recolour, re-letter, re-space, add effects (shadow, outline, gradient, glass) to or rearrange the logo or emblem, and do not substitute a generic education icon. A new variant must be extracted from the approved vector artwork and approved by the Product Owner. If a file appears to differ from `veenakshara-original.png`, report it and keep the originals.

## 3. Colours

| Token | Name | Hex | Use |
|---|---|---|---|
| `brand-navy` | Deep Navy | `#082A59` | Principal identity: the application bar, the wordmark. |
| `brand-purple` | Royal Purple | `#560773` | Complementary accents. |
| `brand-gold` | Golden Yellow | `#FFB000` | Decorative accents and selected highlights (for example the current-page marker on the navy bar). |

- The tokens live in `web/src/design-system/themes.css` (`bg-brand-navy`, `text-brand-purple`, `border-brand-gold` …). They are fixed across themes and are part of the one design system; no second design system.
- Use them selectively. They never replace the semantic success, warning, danger, information, validation or destructive colours, and existing components are not recoloured wholesale.
- **Gold is never text on a light background** (about 1.8:1 against white). On navy it reaches about 7.7:1. White on navy is about 14:1; the light muted text used on the bar (`#CFE3F1`) is about 10.7:1.

## 4. Where each variant goes

| Variant | Where | Component |
|---|---|---|
| **Full logo** | Brand-focused and signed-out screens: home page, sign in, registration, password recovery and reset, invitation acceptance. Responsive width (about 144–240 px); never as a small icon. | `BrandLogo` |
| **Emblem** | Inside the application bar, and anywhere space is too small for the wordmarks. | `BrandEmblem` |
| **Compact identity** | The application bar on every screen: emblem, product name and, below it, the current institution. | `BrandIdentity` |
| **Favicon** | Browser tab, bookmarks, home-screen shortcuts (Next.js metadata files). | `app/favicon.ico`, `app/icon.svg`, `app/apple-icon.png` |

Components are in `web/src/design-system/brand.tsx`; logo markup is not repeated in screens. Prefer SVG; use raster sizes only where a raster is required, and never load the 4096 px file for ordinary screens.

## 5. Application bar convention

```text
[emblem]  VEENAKSHARA
          <current institution>
```

- Emblem on the left (about 44 px, on a light tile so the navy artwork stays visible on the navy bar); **VEENAKSHARA** bold uppercase; the institution name smaller and lighter, directly below, left-aligned. No banner.
- **School context:** the school's authorized display name. **Trust context:** the Trust or organization's authorized display name. **Platform Administration:** an activated platform operator sees "Platform Administration", never a customer name, outside their own memberships.
- **No institution chosen:** VEENAKSHARA alone. Never invent or hard-code an institution name.
- Only names the server reported for the signed-in user (an active membership in `GET /auth/me`) are shown; an identifier in the address never names anything by itself. The name changes when the organization is switched and disappears at sign-out.

## 6. Responsive layout and scaling

- Always keep the artwork's aspect ratio: give one dimension and let the other follow (the components set intrinsic width and height, so nothing shifts while loading). Never stretch, squash or crop the logo.
- Long institution names are shortened with an ellipsis on one line; the full name stays available to assistive technology and as a tooltip, and is shown in full in the page heading.
- No horizontal page overflow; the bar may wrap the navigation onto a second line on narrow screens. Verified at 1440, 1280, 768, 390 and 375 px.
- Brand images have text alternatives: the full logo is announced as "VEENAKSHARA — वीणाक्षर"; the emblem beside the written name is decorative (empty alternative) so the name is not read twice.

## 7. Pending decisions

- **Trademark:** registration pending. Do **not** use ™ or ® and do not claim registration.
- **Domain:** availability reported by the Product Owner; registration not confirmed. Do not configure a production domain.
- **Commercial branding:** tagline, typography beyond the application's existing sans-serif, marketing materials and package/pricing names are not approved.
