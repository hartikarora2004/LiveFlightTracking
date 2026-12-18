# Deploying for free on Render

Render's free plan needs **no credit card**, so you can't be charged. If the free limits run out,
Render pauses the site until the next month instead of billing you.

## One-time setup (about 5 minutes)

1. Open this link and sign in with GitHub when asked:
   **https://render.com/deploy?repo=https://github.com/hartikarora2004/LiveFlightTracking**
2. Render reads `render.yaml` from the repository and shows one service, **india-flight-tracker**, on the **Free** plan.
   Check it says *Free*, then click **Deploy Blueprint** (or **Apply**).
3. Wait 2–3 minutes for the first build. When it says **Live**, open the address it gives you,
   e.g. `https://india-flight-tracker.onrender.com`. The planes appear after about 20 seconds.

After that, every `git push` to the `main` branch redeploys the site automatically.

## What the free plan means for this app

| Limit | What happens |
|---|---|
| Sleeps after 15 min with no visitors | The next visitor waits ~1 minute while it wakes up, then ~20 s for the first scan of India. The page shows "Retrying…" meanwhile. |
| Files are wiped when it sleeps or redeploys | Landing history and parked-plane memory start fresh. Live tracking is unaffected. |
| 750 free hours per month | Enough to run this one service all month, even if kept awake 24/7. Don't create a second free service, or they'll share the 750 hours. |
| Small CPU (0.1 CPU, 512 MB) | Roughly 50–100 people at the same time. |

### Optional: keep it awake

To avoid the 1-minute wake-up, a free uptime checker can visit `https://<your-site>.onrender.com/healthz`
every 10 minutes, e.g. UptimeRobot or cron-job.org (both have free plans). Running 24/7 uses about
744 of the 750 free hours, so it still stays free. Check Render's current terms before relying on this.

## How much traffic it can take

- Each open tab downloads about **18 KB every 3 seconds** (≈ 22 MB per hour). Nothing is downloaded while the tab is in the background.
- The map, aircraft photos and route data load from their own free services, not from your server.
- One shared plane list is built per second for everyone, and each visitor is rate-limited, so one heavy user can't take the site down.

## Data and credits

Live positions come from adsb.fi's open data, which is free for **personal, non-commercial** use with credit
(already shown on the page). Keep the site free and ad-free. For anything commercial, ask adsb.fi for permission.

## Running it locally

```
python server.py
```

Then open http://localhost:8000.
