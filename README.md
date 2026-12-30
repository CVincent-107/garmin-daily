# Daily Garmin summaries

[Read the current JSON](https://raw.githubusercontent.com/CVincent-107/garmin-daily/main/garmin/latest.json) · [Sync status](https://github.com/CVincent-107/garmin-daily/actions/workflows/daily.yml)

This personal project publishes a rolling 30-day window of selected workout and wellness summaries from Garmin Connect. The file first appears after a successful sync. GitHub Actions runs daily at 22:17 Taipei time (14:17 UTC). Scheduled starts can be delayed. The end date in the file identifies the most recent snapshot.

## Reading the data

- `daily` combines steps, heart rate, sleep stages, HRV, stress, Body Battery, active calories and intensity minutes where available.
- `activities` contains top-level workouts by date and sport. Distances and elevation are in meters, duration in seconds, power in watts and heart rate in beats per minute. HRV is in milliseconds. Missing fields are unknown. The last day may be incomplete.
- This is a public feed. Previous versions persist in Git history. The export excludes names, exact activity times, GPS coordinates, identifiers, titles and notes.

## Maintenance

The workflow uses the Garmin Connect [Personal API](https://developer.garmin.com/gc-developer-program/personal/personal-faq/) for personal use. The key belongs only in the repository Actions secret named `GARMIN_PERSONAL_API_KEY`. Never commit a key. Replace the secret when the key expires. Use **Actions → Daily Garmin sync → Run workflow** on main to refresh manually. A failed fetch keeps the previous file. Disable the workflow to pause publishing. Limit write permissions to trusted maintainers, since changes to the workflow or scripts could access the secret.

Run `python3 -I -B test_sync.py` for offline tests using synthetic records. No Garmin key is needed.
