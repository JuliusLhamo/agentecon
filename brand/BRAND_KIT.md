# AgentEcon — Official Brand Kit & Identity Guidelines

A complete, developer-grade brand identity for **AgentEcon** (open-source protocol, GitHub Organization, personal/founder profiles, docs portal, pitch decks, and enterprise SaaS).

---

## 1. Logo Anatomy & Concept

The **AgentEcon Prism ("A-Bridge")** combines three exact protocol metaphors into one geometric monogram:

1. **Interlocking A-Frame:** Two architectural chevrons representing **autonomous caller & specialist agents** (MCP clients and A2A specialists) meeting at a clean, neutral protocol boundary.
2. **V-Chevron Settlement Bridge:** The woven horizontal/V ribbon bridging both legs symbolizes **dynamic EIP-1559 / Virtual-AMM pricing** and **batched Layer-2 USDC settlement** (`settleBatch`).
3. **Verified Emerald Diamond (`#10B981`):** Nestled in the inner apex, representing **verifiable W3C `did:erc8004` identity** and **cryptographic SHA-256 receipt attestation** (`econ-audit`).

---

## 2. Asset Inventory (Where to Use Each File)

### Raster PNG & Favicon Exports (`brand/png/`)
| File | Dimensions | Best Use |
| :--- | :--- | :--- |
| `agentecon-avatar-dark-1024.png` | `1024×1024` | **Primary Avatar** — GitHub Organization avatar, X/Twitter, LinkedIn, Discord, YouTube/Loom channel |
| `agentecon-avatar-dark-512.png` | `512×512` | Fast-loading dark avatar for Slack, Grafana, npm/PyPI badges, grant portals |
| `agentecon-avatar-light-1024.png` | `1024×1024` | Light-mode avatar, white presentation slides, Venture Kick / UZH PDFs, stickers |
| `agentecon-avatar-light-512.png` | `512×512` | Light-mode docs & partner logo walls |
| `agentecon-wordmark-dark.png` | `1520×320` | Dark-mode README header, dark decks, dark docs banners |
| `agentecon-wordmark-light.png` | `1520×320` | Light-mode README header, Venture Kick / Base Grant PDFs, invoices |
| `agentecon-social-card-1280x640.png` | `1280×640` | **GitHub Repository Social Preview** (`Settings → General → Social preview`), OpenGraph `og:image`, X/LinkedIn launch posts |
| `apple-touch-icon-180.png` | `180×180` | iOS / Safari bookmark icon |
| `favicon-32.png` / `favicon.ico` | `32×32` / multi-size | Browser tab favicons for docs portal & `agentecon-cloud` |

### Scalable Vector Masters (`brand/svg/`)
- `agentecon-mark.svg` — Transparent-background vector monogram (overlays, monochrome embroidery, custom scaling)
- `agentecon-avatar-dark.svg` / `agentecon-avatar-light.svg` — Infinitely scalable square avatars
- `agentecon-wordmark-dark.svg` / `agentecon-wordmark-light.svg` — Horizontal lockups (`AgentEcon`)
- `agentecon-social-card.svg` — Editable `1280×640` social banner vector source

### Interactive Visual Spec
- Open [`brand/brand-kit.html`](brand-kit.html) in any browser to inspect dark/light previews, circle vs. squircle avatar crops, one-click HEX color copy swatches, typography scales, and Do's & Don'ts.

---

## 3. Official Color Palette

| Role | Token Name | HEX | RGB | Usage |
| :--- | :--- | :--- | :--- | :--- |
| **Primary Brand** | Base Electric | `#0052FF` | `0, 82, 255` | Primary CTA buttons, active states, bridge accent, Base L2 anchor |
| **Secondary Gradient** | Ledger Cyan | `#06B6D4` | `6, 182, 212` | Hero gradients, data highlights, streaming/metering indicators |
| **Highlight Sky** | Signal Sky | `#38BDF8` | `56, 189, 248` | Dark-mode wordmark accent (`Econ`), links, metric callouts |
| **Verification / Trust** | Verified Emerald | `#10B981` | `16, 185, 129` | Verification diamond, `econ-audit PASS`, SLA verified badges |
| **Dark Canvas** | Obsidian Navy | `#0B1120` | `11, 17, 32` | Primary dark background, GitHub Org avatar canvas, light-mode wordmark |
| **Dark Surface** | Slate Surface | `#0F172A` | `15, 23, 42` | Cards, panels, code blocks, dashboard widgets |
| **Dark Border** | Graphite Line | `#1E293B` | `30, 41, 59` | Hairline strokes and card borders |
| **Light Canvas** | Cloud White | `#F8FAFC` | `248, 250, 252` | Light-mode avatar & documentation backgrounds |
| **Alert / Circuit Breaker** | Amber Guard | `#F59E0B` | `245, 158, 11` | Budget threshold warnings (`>85%`) |
| **Hard Stop / Slash** | Crimson Block | `#EF4444` | `239, 68, 68` | `BLOCK_BUDGET_CAP`, kill-switch active, tampered ledger alerts |

---

## 4. Typography System

- **Display & Wordmark:** `Space Grotesk` (Bold `700` / ExtraBold `800`, tight tracking `-0.025em`) — geometric Swiss-tech feel matching the angular A-prism mark. Fallback: `Inter`, `-apple-system`, `sans-serif`.
- **UI & Body Copy:** `Inter` (`400` / `500` / `600`) — maximum readability in technical documentation, dashboards, and grant proposals.
- **Code, DIDs, Hashes & CLI:** `JetBrains Mono` (`500` / `600`) — for `did:erc8004:...`, `0x...` addresses, `econ-proxy`, and metric labels.

---

## 5. Usage Rules (Do's & Don'ts)

- **Naming:** Always write **`AgentEcon`** (one word, capital `A` and `E`, no hyphen, no space). For CLI/repo identifiers use lowercase `agentecon` / `econ-proxy` / `econ-audit`.
- **Clear Space:** Maintain at least `20%` padding around the outer triangle of the monogram on all four sides (already built into `agentecon-avatar-*.png` so circular crops on X/LinkedIn and rounded-square crops on GitHub Org never clip any tip!).
- **Minimum Sizes:** Monogram mark ≥ `16px` (`favicon-32.png`); full wordmark ≥ `140px` wide.
- **Do Not:** Stretch or distort the aspect ratio, recolor the emerald verification diamond to red/orange, place the dark gradient mark directly on a mid-blue background without contrast, or add drop shadows/3D bevels to the flat vector mark.

---

## 6. Quick Setup Checklist (GitHub, Org & Social Profiles)

1. **GitHub Profile / Future GitHub Org (`github.com/agentecon`):** Upload `brand/png/agentecon-avatar-dark-1024.png`.
2. **GitHub Repository Social Preview:** Go to `JuliusLhamo/agentecon → Settings → General → Social preview → Edit` and upload `brand/png/agentecon-social-card-1280x640.png`.
3. **X / Twitter & LinkedIn:** Use `brand/png/agentecon-avatar-dark-1024.png` as avatar and `brand/png/agentecon-social-card-1280x640.png` as header/link preview card.
4. **Venture Kick / Base Grant / UZH Pitch Decks:** Use `brand/png/agentecon-wordmark-light.png` on light slides and `brand/png/agentecon-wordmark-dark.png` on dark title slides.
