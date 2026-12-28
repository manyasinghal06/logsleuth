# Free public demo (Vercel + Render)

The public site shows **saved runs of the real agents** and the **benchmark**. "Break the shop" needs Docker, the
databases and a Gemini key, so it stays on your own computer (show it in a video).

    browser  ->  Vercel (dashboard, Next.js)  ->  Render free web service (backend, FastAPI, demo mode)

No secrets are on the internet: the demo backend has no Gemini key and no shop.

## 1. Put the saved runs in git
    python -m backend.export_replays        # copies agent/runs/batch -> backend/replays (small files)
    git add backend/replays && git commit -m "Saved runs for the public demo" && git push

## 2. Backend on Render (free)
1. render.com -> sign in with GitHub -> New -> Blueprint -> pick the logsleuth repo (it reads `render.yaml`).
2. When asked for `CORS_ORIGINS`, leave it empty for now (you add it after step 3).
3. Wait for the first deploy. Open `https://<your-service>.onrender.com/api/health`: it must show `"demo": true`.

## 3. Dashboard on Vercel (free)
1. vercel.com -> sign in with GitHub -> Add New -> Project -> pick the repo.
2. Root Directory: `dashboard`. Framework: Next.js (detected).
3. Environment variable: `NEXT_PUBLIC_API_URL` = your Render address, no slash at the end.
4. Deploy. Then copy the address Vercel gives you (https://....vercel.app).

## 4. Tell the backend which page may talk to it
Render -> your service -> Environment -> `CORS_ORIGINS` = the Vercel address (no slash at the end) -> save (it redeploys).

## Good to know
- A free Render service sleeps after 15 minutes without visitors and needs about a minute to wake up. The dashboard
  says "Waking the free server..." and retries by itself.
- Vercel's free plan is for personal, non-commercial projects.
- Every push to GitHub redeploys both sites.
