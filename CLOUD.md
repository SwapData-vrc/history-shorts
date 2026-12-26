# Running in the cloud (PC can be off)

GitHub Actions runs `cloud_run.py` every 2 hours on GitHub's computers. Each run picks a topic, writes and checks the script, makes the video, and uploads it to YouTube. A run takes about 15–25 minutes (the first one is slower because it downloads the language model).

## 1. Make the repo

1. On github.com, create a new repository. Make it **Public**.
   - Public repos get unlimited free Actions minutes.
   - Private repos get about 2,000 free minutes a month. Runs every 2 hours at ~20 minutes each would use about 7,200, so a private repo would stop partway through the month.
   - Your keys are NOT in the code (see step 2), so public is safe.
2. Push this folder to it:
   ```
   cd C:\Users\dhava\history-shorts-cloud
   git remote add origin https://github.com/<you>/<repo>.git
   git push -u origin master
   ```

## 2. Add your two keys as secrets

In the repo: **Settings > Secrets and variables > Actions > New repository secret**. Add two:

| Name | Value |
|---|---|
| `YT_CLIENT_SECRET` | the full contents of `C:\Users\dhava\history-shorts\secrets\client_secret.json` |
| `YT_TOKEN` | the full contents of `C:\Users\dhava\history-shorts\secrets\token.json` |

Open each file in Notepad, copy everything, paste it in. GitHub hides secrets after saving; nobody can read them from the repo.

## 3. Stop the login from expiring every 7 days

While your Google app is in "Testing", the login expires after 7 days and cloud uploads would stop.

1. Google Cloud Console > **Google Auth Platform > Audience** > **Publish app** (changes status to "In production"). You don't need Google's verification for your own account; you'll just keep seeing the "unverified app" warning when you log in.
2. Log in again so you get a long-lasting token:
   ```
   cd C:\Users\dhava\history-shorts
   python publish.py auth
   ```
3. Update the `YT_TOKEN` secret with the new contents of `secrets\token.json`.

## 4. Turn off the PC version

Otherwise videos get posted twice:
```
schtasks /Delete /TN HistoryShortsPublish /F
```

## 5. Check it works

- Repo > **Actions** tab > **shorts** > **Run workflow** to start a run now instead of waiting.
- Click the run to watch it. The "make + upload one short" step prints `posted ... -> https://youtube.com/shorts/...` when it worked.
- The finished video is also attached to the run for 3 days (under "Artifacts") so you can watch it.
- Each run saves the topic it used to `topics/auto_done.txt` in the repo, so topics don't repeat. This also keeps the repo active; GitHub pauses scheduled runs on repos with no activity for 60 days.

## Notes

- Same limits as before: until Google audits your API project, uploads may still be forced to private.
- Times are in UTC (runs at :25 past every even hour UTC).
- To change how often it runs, edit the `cron` line in `.github/workflows/shorts.yml`.
- To pause it: Actions tab > shorts > "..." > **Disable workflow**.
