# Opportunity Radar

Every morning this project scans Hacker News and Stack Exchange for people asking for tools that don't exist. AI pulls out each unmet need and scores it, and the results go to a live dashboard. It can also message you a daily digest on Telegram.

It runs free on GitHub, so you don't need a server.

```
GitHub Actions (daily, 07:00 West Africa)
   └─ scanner/scan.py
        ├─ sources.py   → Hacker News + Stack Exchange posts
        ├─ analyze.py   → Gemini (free) finds and scores needs
        └─ writes docs/data.json
GitHub Pages            → docs/index.html shows the dashboard
Telegram (optional)     → daily digest of new opportunities
```

## Setup (about 15 minutes)

### 1. Put the code on GitHub
1. Create a free account at github.com if you don't have one.
2. Click **New repository**, name it `opportunity-radar`, choose **Public**, and click **Create**. Public repos get unlimited free Actions minutes.
3. On the new repo page, click **uploading an existing file** and drag in **everything inside** this folder, including the `.github` folder. If the browser hides `.github`, create the file `.github/workflows/scan.yml` with **Add file → Create new file** and paste its contents.
4. Click **Commit changes**.

### 2. Get a free Gemini API key
1. Go to https://aistudio.google.com/apikey and sign in with a Google account.
2. Click **Create API key** and copy it.
3. In your repo, go to **Settings → Secrets and variables → Actions → New repository secret**.
   - Name: `GEMINI_API_KEY`
   - Secret: paste the key

The scanner picks the newest free Gemini Flash model by itself. To force a specific one, add a **Variable** (not a secret) named `GEMINI_MODEL`.

*Alternative:* add `ANTHROPIC_API_KEY` instead to use Claude. This costs a few cents a day.
*No key at all:* the scanner still runs, but each post becomes its own rough entry with no grouping or AI scoring.

### 3. Turn on the dashboard
1. Go to **Settings → Pages**.
2. Under **Build and deployment**, set **Source: Deploy from a branch**, **Branch: main**, and **Folder: /docs**. Click **Save**.
3. After a minute your dashboard is live at `https://YOUR-USERNAME.github.io/opportunity-radar/`.

### 4. Run the first scan
1. Go to the **Actions** tab. If asked, click **I understand my workflows, go ahead and enable them**.
2. Click **Daily opportunity scan → Run workflow → Run workflow**.
3. Wait about 2 minutes, then refresh your dashboard. New opportunities show in blue.

From now on it runs every day by itself.

### 5. Optional: daily Telegram digest
1. In Telegram, message **@BotFather**, send `/newbot`, and follow the steps. Copy the **token** it gives you.
2. Send any message to your new bot.
3. Open `https://api.telegram.org/botYOUR_TOKEN/getUpdates` in a browser and find `"chat":{"id": 123456789` in the reply. That number is your chat ID.
4. Add two repository **secrets**: `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`.
5. Optional: add a **variable** `DASHBOARD_URL` with your Pages link, so the digest links to it.

## How scoring works
Each need gets 1–5 on five things, which combine into a score out of 100:

| Factor | Weight | Meaning |
|---|---|---|
| How often asked | 25% | Gets a boost each time the need shows up again in new posts |
| Would pay | 25% | Signs people would spend money |
| Pain level | 20% | How much the problem hurts |
| Open market | 20% | How few good solutions exist |
| Build speed | 10% | How fast one developer could ship a first version |

When the same need appears in new posts, the radar merges them into one opportunity. Its mention count goes up and links to the posts collect under **Evidence**.

## Changing what it listens to
- **Phrases:** edit `NEED_PHRASES` in `scanner/sources.py`.
- **Stack Exchange sites:** edit `SE_SITES`. Any site name from stackexchange.com/sites works, such as `superuser` or `android`.
- **New source:** write a function that returns posts in the same shape and add it to `SOURCES`.
- **Schedule:** change the `cron` line in `.github/workflows/scan.yml`.

## Why not Reddit?
In late 2026 Reddit stopped approving new API access and turned off RSS feeds, so it can't be scanned reliably without paid data access. If you ever get approved API access, add it as a new source.

## Run it on your own computer
```
export GEMINI_API_KEY=your-key
python scanner/scan.py
python -m http.server -d docs 8000   # then open http://localhost:8000
```
It needs only Python 3.9+, with nothing to install.
