# Stage 8 — Frontend foundation

## Delivered

- React, TypeScript, Vite, Tailwind CSS, React Router, TanStack Query, Zustand, Sonner, Lucide, Recharts, and MapLibre frontend foundation. Vite 7 is pinned for a stable Rollup build on Windows; React Router 7 includes the patched router release.
- Sign-in and registration screens wired to the existing `/api/v1/auth` contract, persisted access token, session revalidation, protected routes, and sign-out.
- Responsive application shell with Overview, Projects, and Settings routes; mobile navigation; light and dark themes; shared API client and error handling.
- Overview and project register fetch live project data and health status from the backend. Empty, loading, and request-error states are represented without synthetic project data.
- Vite development proxy for `/api` and `/ws`; frontend container updated to Node 22.

## Verification

- Reviewed the frontend auth request and response fields against `backend/app/auth/schemas.py` and the project response schema.
- `npm install` generated `package-lock.json`.
- Clean `npm ci` passed from the lockfile.
- `npm run build` passed after the clean install: TypeScript project compilation and Vite production bundling completed successfully. The output bundle includes the application assets in `frontend/dist`.
- `npm audit --audit-level=moderate` passed with zero vulnerabilities.

## Verification notes

- Vite 8's Rolldown Windows native binding could not be loaded in this environment. Pinning Vite 7 resolved the bundler failure; the resulting production build passed.
- npm notes that Recharts 2.x is no longer actively maintained; the current frontend does not yet use Recharts charts. Upgrade to Recharts 3 when chart screens are introduced and verify their APIs then.
