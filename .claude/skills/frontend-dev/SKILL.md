---
name: frontend-dev
description: Conventions for the Vouch AI Next.js frontend. Use when adding or changing pages, components, styling, the landing page, or the typed API client in frontend/.
---

# Frontend conventions

Stack: Next.js 15 (app router), React 19, Tailwind 4, supabase-js. No component library.

## Structure

| Path | Purpose |
|---|---|
| `app/page.tsx` | Public landing page. Server component. Must not import supabase. |
| `app/login`, `audits`, `runs/[id]`, `review`, `admin` | App pages, all client components |
| `components/Shell.tsx` | Auth gate, nav filtered by role, `useMe()` hook. Wrap every app page in it. |
| `components/Badges.tsx` | `SeverityBadge`, `StatusBadge` |
| `lib/api.ts` | Typed client. Every backend call goes through `request()`, which attaches the JWT. |
| `lib/supabase.ts` | Supabase client. Used for auth and Realtime only. |

## Adding an app page

1. Create `app/<route>/page.tsx` with `"use client"`.
2. Put the content in a component and export `<Shell><Content /></Shell>`.
3. Add a nav entry with `roles` in `Shell.tsx`. Page access is checked there, not per page.
4. Add the endpoint and its types to `lib/api.ts`. Do not call `fetch` in pages.

Backend is the authority on permissions. Hiding a button is convenience, never security.

## Theme

Tokens live in `app/globals.css` under `@theme inline`. Change colours there only.

`mist` background, `paper` cards, `ink` text and dark sections, `lime` accent, `sage` and
`sage-soft` surfaces and borders, `muted` secondary text. Lime is loud: banner, closing
call to action, one badge, accent text in dark sections. Do not spread it further.

Fonts: EB Garamond for `h1`-`h3` (weight 400, italic for emphasis words), Figtree for body.
Both load through `next/font` in `app/layout.tsx`. Shapes: `rounded-[2rem]` or
`rounded-[2.5rem]` panels, `rounded-full` buttons.

The app pages (`audits`, `runs`, `review`, `admin`) still use some slate classes. When
touching one, move it to the tokens above.

## Landing page claims

The stat strip and copy state facts from `ARCHITECTURE.md` (7 rules, findings carry
evidence, LLM never creates a finding). If the rules or workflow change, update the copy.

## Realtime

The run page subscribes to `agent_steps` inserts and `audit_runs` updates and reloads.
Always remove the channel in the effect cleanup.

## Gotchas

- Do not run `npm run build` while `npm run dev` runs. Delete `.next` if it crashes.
- A production build needs `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_ANON_KEY` set
  (dummy values are fine) because client pages import the Supabase client.
- Check types with `npx tsc --noEmit`. You cannot see the page, so say so when reporting visual work.
