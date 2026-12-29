# ChanaUnleashed Site

Free static website for all 9 ChanaUnleashed podcasts. A Python script reads the
9 RSS feeds in `feeds.json` and builds a page for every show and every episode
into `dist/`. GitHub Actions rebuilds it daily and publishes it to GitHub Pages.
Hosting cost: $0. No ads.

## Chanaka: exact steps to put it online

1. Sign in to GitHub with the luckbringmewealth@gmail.com account:
   https://github.com/login
2. Create a new repository:
   https://github.com/new
   - Repository name: `chanaunleashed.github.io`
   - Public
   - Do NOT tick "Add a README file" (this folder already has one)
   - Click **Create repository**
3. Upload these files (everything in this folder except `dist/`):
   `feeds.json`, `build.py`, `README.md`, `favicon.png`, `products.json`,
   and `.github/workflows/deploy.yml`.
   Easiest on PC: in the empty repo click **uploading an existing file**,
   drag the files in, then **Commit changes**.
   (The `.github` folder must keep its name exactly.)
4. In the repo go to **Settings → Pages**.
   Under **Build and deployment → Source**, choose **GitHub Actions**.
5. Go to the **Actions** tab → **Build and Deploy Podcast Site** →
   **Run workflow** → **Run workflow**.
6. Wait 1–2 minutes. The site is live at:
   https://chanaunleashed.github.io/
   (If the GitHub username is different, the address changes to match it.
   Then update `SITE_URL` in `.github/workflows/deploy.yml` to the real
   address and run the workflow again, so canonical links and the sitemap
   point to the right place.)
7. Add the site address to Amazon Associates: Associates Central →
   Account Settings → your websites/apps list → add the full site URL.
   Do this before sharing episode pages with affiliate links.
8. Add the site link to Linktree and social bios.

After that it runs itself: new episodes appear automatically every day
(03:17 UTC) and whenever files change. To rebuild immediately, use
Actions → Run workflow.

## Custom domain later (optional)

Buy a domain (about $10/year), then in the repo:
**Settings → Pages → Custom domain**, type the domain, and set the DNS
records GitHub shows you at the domain registrar. Then change `SITE_URL`
in `.github/workflows/deploy.yml` to `https://your-domain` and re-run
the workflow. Hosting stays free.

## Local preview

```bash
cd chanaunleashed-site
python3 build.py
python3 -m http.server --directory dist 8000
```

Open http://localhost:8000

## Files

- `feeds.json` — the 9 shows and their RSS feeds
- `build.py` — site builder (Python standard library only)
- `.github/workflows/deploy.yml` — daily automatic build + deploy
- `dist/` — built site (generated, not committed)
