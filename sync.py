"""Publish only selected Garmin metrics. Python 3.11+ standard library."""
import datetime as dt
import http.client
import json
import math
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlencode

HOST = "personal.connectapi.garmin.com"
TAIPEI = dt.timezone(dt.timedelta(hours=8))
DAYS = 30
TARGET = Path("garmin/latest.json")
TOKEN_PATH = "/personalapitoken-service/personal-api/personal-api-key/token"
DAILY = "/usersummary-service/v2/dailysummaries"
SLEEP = "/sleep-service/sleep/dailySleepSummariesByDate"
HRV = "/hrv-service/hrv/daily"
ACTIVITY = "/activitylist-service/activities/search/activities"

# No raw records, account identifiers, locations, titles, notes or exact times.
HEALTH_FIELDS = {
    "steps": "movement.steps.value|totalSteps", "resting_hr_bpm": "heartRate.restingValue|restingHeartRate",
    "max_hr_bpm": "heartRate.maxValue|maxHeartRate", "stress_avg": "stress.avgLevel|averageStressLevel",
    "body_battery_high": "bodyBattery.maxValue|bodyBatteryHighestValue",
    "body_battery_low": "bodyBattery.minValue|bodyBatteryLowestValue",
    "active_kcal": "calories.burnedActive|activeKilocalories",
    "moderate_min": "intensityMinutes.moderate|moderateIntensityMinutes",
    "vigorous_min": "intensityMinutes.vigorous|vigorousIntensityMinutes",
}
SLEEP_FIELDS = {
    "sleep_s": "sleepTimeSeconds", "rem_s": "remSleepSeconds", "deep_s": "deepSleepSeconds",
    "light_s": "lightSleepSeconds", "awake_s": "awakeSleepSeconds",
    "sleep_score": "sleepScores.overall.value|sleepScore",
}
HRV_FIELDS = {"hrv_ms": "lastNightAvg", "hrv_week_avg_ms": "weeklyAvg"}
WORKOUT_FIELDS = {
    "duration_s": "duration", "moving_s": "movingDuration", "distance_m": "distance",
    "elevation_gain_m": "elevationGain", "avg_hr_bpm": "averageHR", "max_hr_bpm": "maxHR",
    "kcal": "calories", "avg_power_w": "avgPower|averagePower",
    "aerobic_effect": "aerobicTrainingEffect", "anaerobic_effect": "anaerobicTrainingEffect",
}

class SyncError(Exception):
    """Only safe, pre-defined messages may be printed in public logs."""

def request(label, path, credential, authenticate=False):
    for attempt in range(3):
        conn = http.client.HTTPSConnection(HOST, timeout=35)
        try:
            conn.request("POST" if authenticate else "GET", path, headers={
                "Authorization": ("ApiKey " if authenticate else "Bearer ") + credential,
                "Accept": "*/*", "User-Agent": "Trailnote/1.0",
            })
            response = conn.getresponse()
            status = response.status
            if status == 204 and not authenticate:
                return []
            if status == 200:
                body = response.read(32_000_001)
                if len(body) > 32_000_000:
                    raise SyncError(f"{label}: response too large.")
                if authenticate:
                    token = body.decode().strip().strip('"')
                    if not re.fullmatch(r"[a-zA-Z0-9_.-]+", token):
                        raise SyncError("Unexpected token format.")
                    return token
                return json.loads(body)
            if status not in (429, 500, 502, 503, 504) or attempt == 2:
                raise SyncError(f"{label}: Garmin returned HTTP {status}.")
        except (OSError, http.client.HTTPException):
            if attempt == 2:
                raise SyncError(f"{label}: Garmin connection failed.") from None
        finally:
            conn.close()
        time.sleep(15 * (attempt + 1))

def rows(payload, wrapper):
    if isinstance(payload, dict):
        payload = payload.get(wrapper)
    if not isinstance(payload, list) or any(not isinstance(r, dict) for r in payload):
        raise SyncError("Unexpected response format. Previous file retained.")
    return payload

def pick(source, fields):
    output = {}
    for name, paths in fields.items():
        for path in paths.split("|"):
            value = source
            for segment in path.split("."):
                value = value.get(segment) if isinstance(value, dict) else None
            if type(value) not in (float, int) or not math.isfinite(value) or not 0 <= value <= 100_000_000:
                continue
            if value == 0 and name.endswith(("_bpm", "_ms")):
                continue
            output[name] = round(value, 2)
            break
    return output

def calendar_day(value):
    if not isinstance(value, str) or not re.match(r"^\d{4}-\d{2}-\d{2}", value):
        raise SyncError("Unexpected Garmin calendar date.")
    return dt.date.fromisoformat(value[:10])

def snapshot(end, fetch):
    start = end - dt.timedelta(days=DAYS-1)
    daily, workouts, ids = {}, [], set()
    for offset in range(0, DAYS, 28):
        first = start + dt.timedelta(days=offset)
        last = min(end, first + dt.timedelta(days=27))
        dates = "?" + urlencode(dict(startDate=first, endDate=last))
        for label, path, wrapper, fields in (
            ("Health", DAILY+dates, "data", HEALTH_FIELDS),
            ("Sleep", SLEEP+dates, "dailySleepSummaries", SLEEP_FIELDS),
            ("HRV", f"{HRV}/{first}/{last}", "hrvSummaries", HRV_FIELDS),
        ):
            for record in rows(fetch(label, path), wrapper):
                values = pick(record, fields)
                if not values or not record.get("calendarDate"):
                    continue
                day = calendar_day(record["calendarDate"])
                if first <= day <= last:
                    daily.setdefault(day, {"date": str(day)}).update(values)

    for offset in range(0, 10000, 100):
        query = urlencode(dict(start=offset, limit=100, startDate=start, endDate=end))
        batch = rows(fetch("Workouts", ACTIVITY+"?"+query), "activities")
        previous = len(ids)
        for item in batch:
            ident = item.get("activityId")
            if ident is not None:
                if ident in ids:
                    continue
                ids.add(ident)
            if item.get("parentId") not in (None, 0, "0"):
                continue
            day = calendar_day(item.get("startTimeLocal"))
            if not start <= day <= end:
                continue
            activity_type = item.get("activityType") or {}
            sport = activity_type.get("typeKey") or ""
            if not re.fullmatch("[a-z][a-z0-9_]{0,55}", sport):
                sport = "other"
            workouts.append({"date": str(day), "sport": sport, **pick(item, WORKOUT_FIELDS)})
        if len(batch) < 100:
            break
        if previous == len(ids):
            raise SyncError("Workouts pagination stalled.")
    else:
        raise SyncError("Too many workouts.")
    if not daily and not workouts:
        raise SyncError("No data available. Previous file retained.")
    return {
        "schema": "trailnote.public.v1", "source": "Garmin Connect",
        "start_date": str(start), "end_date": str(end), "window_timezone": "Asia/Taipei",
        "notes": "Dates inclusive. Latest day may be partial. Missing values are unknown. "
                 "Workout dates are local. HRV is overnight mean in ms. Durations in seconds, distances in meters.",
        "daily": [daily[d] for d in sorted(daily)],
        "activities": sorted(workouts, key=lambda row: row["date"]),
    }

def main():
    key = os.environ.get("GARMIN_PERSONAL_API_KEY", "").strip()
    if not key:
        raise SyncError("Set GARMIN_PERSONAL_API_KEY in repository Actions secrets and run again.")
    token = request("Authentication", TOKEN_PATH, key, authenticate=True)
    result = snapshot(dt.datetime.now(TAIPEI).date(), lambda label, path: request(label, path, token))
    text = json.dumps(result, ensure_ascii=True, indent=2, allow_nan=False) + "\n"
    if key in text or token in text:
        raise SyncError("Credential check failed.")
    TARGET.parent.mkdir(exist_ok=True)
    if TARGET.is_symlink() or TARGET.parent.is_symlink():
        raise SyncError("Unsafe output path.")
    temp = TARGET.with_suffix(".tmp")
    with temp.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(text)
    temp.replace(TARGET)
    print("Snapshot ready.")

if __name__ == "__main__":
    try:
        main()
    except SyncError as exc:
        sys.exit(str(exc))
    except Exception:
        sys.exit("Unexpected response or local file error. Raw details suppressed for privacy.")
