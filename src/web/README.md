# Univox PWA

A Progressive Web App built with Next.js 14, Tailwind CSS, and the "Calm Tech" design system.

## Features

### PWA Configuration
- **Manifest**: Configured for standalone display (hides browser UI)
- **Viewport**: Prevents zooming (`maximum-scale=1, user-scalable=0`)
- **Pull-to-Refresh**: Disabled via CSS (`overscroll-behavior-y: none`)
- **Theme**: Sage green (#6A8D73) theme color for mobile browsers

### Calm Tech Design System
- **Palette**: Sage greens, sand beiges, and slate grays
- **Typography**: Inter font family, 16px base (prevents iOS zoom)
- **Touch Targets**: All interactive elements are 44x44px minimum
- **Interactions**: `:active` states with scale feedback instead of hover

### Responsive Navigation
- **Desktop (>768px)**: Fixed vertical sidebar
  - Logo at top
  - Navigation links in middle
  - Profile section at bottom
- **Mobile (<768px)**: Fixed bottom tab bar
  - Home, Chat, Profile tabs with Lucide icons

## Project Structure

```
src/web/
├── app/                    # Next.js App Router
│   ├── layout.tsx         # Root layout with viewport config
│   ├── page.tsx           # Home page
│   ├── globals.css        # Calm Tech design system
│   ├── chat/
│   │   └── page.tsx       # Chat page
│   └── profile/
│       └── page.tsx       # Profile page
├── components/
│   └── Navigation.tsx     # Responsive navigation component
├── public/
│   └── manifest.json      # PWA manifest
├── package.json
├── tailwind.config.ts     # Tailwind with custom colors
├── next.config.js         # Next.js config with export
└── tsconfig.json
```

## Getting Started

1. Install dependencies:
   ```bash
   npm install
   ```

2. Run development server:
   ```bash
   npm run dev
   ```

3. Build for production:
   ```bash
   npm run build
   ```

## Customization

### Colors
Edit `tailwind.config.ts` to customize the Calm Tech palette:
- `sage`: Green tones
- `sand`: Beige tones
- `slate`: Gray tones

### Navigation
Edit `components/Navigation.tsx` to:
- Add/remove navigation items
- Change icons (from Lucide React)
- Adjust responsive breakpoints

## PWA Icons

Add the following icon files to `public/`:
- `icon-192x192.png`
- `icon-512x512.png`

These are referenced in `manifest.json` for the PWA install prompt.

## Browser Support

- Chrome/Edge (recommended for PWA features)
- Safari (iOS 11.3+ for PWA support)
- Firefox
