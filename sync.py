"""Publish only selected Garmin metrics. Python 3.11+ standard library."""
import datetime as dt
import http.client
import json
import math
import os
import re
import sys
import time
import calendar
from collections import defaultdict, Counter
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

class RangeError(SyncError):
    pass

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
            if status == 400 and label in ("Health", "Sleep", "HRV"):
                raise RangeError(f"{label}: date range rejected.")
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
        if wrapper in payload and payload[wrapper] is None:
            return []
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

ONE = dt.timedelta(days=1)

def read_range(fetch, label, first, last, wrapper):
    dates = "?" + urlencode(dict(startDate=first, endDate=last))
    path = {"Health": DAILY+dates, "Sleep": SLEEP+dates, "HRV": f"{HRV}/{first}/{last}"}[label]
    try:
        return rows(fetch(label, path), wrapper)
    except RangeError:
        if (last-first).days < 28:
            raise
        mid = first + dt.timedelta(days=(last-first).days//2)
        return (read_range(fetch, label, first, mid, wrapper) +
                read_range(fetch, label, mid+ONE, last, wrapper))

def snapshot(end, fetch, start=None, full=False, allow_empty=False):
    start = start or end - (DAYS-1)*ONE
    daily, workouts, ids = {}, [], set()
    offset = 0
    while True:
        params = dict(start=offset, limit=100)
        if not full:
            params.update(startDate=start, endDate=end)
        query = urlencode(params)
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
            if day > end or (not full and day < start):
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
        offset += len(batch)
    if full:
        # Scan the Garmin wellness era, including gaps. The workout list has no lower bound.
        start = min([dt.date(2014, 1, 1)] + [calendar_day(r["date"]) for r in workouts])
    for label, wrapper, fields, span in (
        ("Health", "data", HEALTH_FIELDS, 360),
        ("HRV", "hrvSummaries", HRV_FIELDS, 180),
        ("Sleep", "dailySleepSummaries", SLEEP_FIELDS, 30),
    ):
        first = min(start,dt.date(2000,1,1)) if full and label=="Health" else start
        while first <= end:
            last = min(end, first + (span-1)*ONE)
            for record in read_range(fetch, label, first, last, wrapper):
                values = pick(record, fields)
                if not values or not record.get("calendarDate"):
                    continue
                day = calendar_day(record["calendarDate"])
                if first <= day <= last:
                    daily.setdefault(day, {"date": str(day)}).update(values)
            first = last+ONE
        if full and daily:
            start = min(start,min(daily))
        if full:
            print(label + " history checked.", flush=True)
    if not daily and not workouts and not allow_empty:
        raise SyncError("No data available. Previous file retained.")
    return document(start, end, [daily[d] for d in sorted(daily)], sorted(workouts, key=lambda row: row["date"]))

def document(start, end, daily, workouts):
    return {
        "schema": "trailnote.public.v1", "source": "Garmin Connect",
        "start_date": str(start), "end_date": str(end), "window_timezone": "Asia/Taipei",
        "notes": "Dates inclusive. Latest day may be partial. Missing values are unknown. "
                 "Workout dates are local. HRV is overnight mean in ms. Durations in seconds, distances in meters.",
        "daily": daily, "activities": workouts,
    }

def stats(daily, activities):
    dates = [row["date"] for row in daily + activities]
    averages = {}
    for k in ("steps","resting_hr_bpm","hrv_ms","sleep_s","sleep_score","stress_avg",
              "body_battery_high","body_battery_low","active_kcal"):
        values = [r[k] for r in daily if k in r]
        if values:
            averages[k] = {"mean": round(math.fsum(values)/len(values), 2), "days": len(values)}
    result = {
        "first_record": min(dates), "last_record": max(dates),
        "daily_records": len(daily), "averages": averages,
        "workouts": len(activities), "workout_days": len({a["date"] for a in activities}),
        "workouts_by_sport": dict(sorted(Counter(a["sport"] for a in activities).items())),
    }
    for k in ("distance_m", "duration_s"):
        values = [r[k] for r in activities if k in r]
        if values:
            result[k] = {"total": round(math.fsum(values), 2), "workouts": len(values)}
    return result

def month_path(month):
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
        raise SyncError("Bad archive month.")
    return month.replace("-", "/") + ".json"

def daily_gaps(daily):
    """Report internal gaps only, never infer missing dates before the first reading."""
    gaps = []
    for a,b in zip(daily,daily[1:]):
        first, last = calendar_day(a["date"])+ONE, calendar_day(b["date"])-ONE
        if first <= last:
            gaps.append({"from":str(first), "through":str(last), "days":(last-first).days+1})
    return gaps

def archive(sources, end, checked=None):
    """Newer daily fields win. Refresh whole workout days to preserve same-day repeats."""
    health, sports = {}, {}
    for source in sources:
        if source["schema"] != "trailnote.public.v1":
            raise SyncError("Unknown snapshot format.")
        for row in source["daily"]:
            day = str(calendar_day(row["date"]))
            if day != row["date"] or day > str(end):
                raise SyncError("Invalid archive date.")
            fields = HEALTH_FIELDS | SLEEP_FIELDS | HRV_FIELDS
            safe = pick(row, {k:k for k in fields})
            if len(safe)+1 != len(row):
                raise SyncError("Unexpected daily field.")
            health.setdefault(day, {"date":day}).update(safe)
        incoming = defaultdict(list)
        for row in source["activities"]:
            day = str(calendar_day(row["date"]))
            if day != row["date"] or day > str(end) or not re.fullmatch("[a-z][a-z0-9_]{0,55}", row["sport"]):
                raise SyncError("Invalid workout.")
            values = pick(row, {k:k for k in WORKOUT_FIELDS})
            if len(values)+2 != len(row):
                raise SyncError("Unexpected workout field.")
            incoming[day].append({"date":day, "sport":row["sport"], **values})
        # Keep the older set if a partial reply would silently drop sessions.
        for date, group in incoming.items():
            if len(group) >= len(sports.get(date, [])):
                sports[date] = group

    daily = [health[d] for d in sorted(health)]
    activities = [row for d in sorted(sports) for row in sports[d]]
    if not daily and not activities:
        raise SyncError("No data to archive.")
    files, months = {}, {}
    grouped = defaultdict(lambda: ([], []))
    for i, series in enumerate((daily, activities)):
        for row in series:
            grouped[row["date"][:7]][i].append(row)
    for month in sorted(grouped):
        first = dt.date.fromisoformat(month+"-01")
        last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
        path = month_path(month)
        files[path] = document(first, min(end,last), *grouped[month])
        months[month] = {"file":path, **stats(*grouped[month])}
    lower = end - (DAYS-1)*ONE
    latest = document(lower,end,[r for r in daily if r["date"] >= str(lower)],
                      [r for r in activities if r["date"] >= str(lower)])
    files["latest.json"] = files[TARGET.as_posix()] = latest
    files["summary.json"] = {
        "schema":"trailnote.archive.v1", "source":"Garmin Connect", "window_timezone":"Asia/Taipei",
        "as_of": str(end), "last_full_scan": checked, "latest":"latest.json",
        "overall": stats(daily, activities), "daily_gaps":daily_gaps(daily), "months":months,
    }
    return files

def save_files(root, files, secrets=()):
    # Only the final git commit publishes the set, after every file passes validation.
    for name, content in files.items():
        target = root / name
        if target.parent.is_symlink() or target.is_symlink():
            raise SyncError("Unsafe output path.")
        text = json.dumps(content, ensure_ascii=True, indent=2, allow_nan=False) + "\n"
        if any(value in text for value in secrets):
            raise SyncError("Credential check failed.")
        if target.exists() and target.read_text(encoding="utf-8") == text:
            continue
        target.parent.mkdir(exist_ok=True)
        temp = target.with_suffix(".tmp")
        with temp.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        temp.replace(target)

def previous(root):
    index_file = root / "summary.json"
    if not index_file.exists():
        return {}, [json.loads((root / TARGET).read_text())] if (root / TARGET).exists() else []
    index = json.loads(index_file.read_text())
    docs = []
    for month in index["months"]:
        doc = json.loads((root/month_path(month)).read_text())
        if any(r["date"][:7] != month for r in doc["daily"] + doc["activities"]):
            raise SyncError("Misfiled archived data.")
        docs.append(doc)
    return index, docs

def main():
    key = os.environ.get("GARMIN_PERSONAL_API_KEY", "").strip()
    if not key:
        raise SyncError("Set GARMIN_PERSONAL_API_KEY in repository Actions secrets and run again.")
    token = request("Authentication", TOKEN_PATH, key, authenticate=True)
    root = Path(".")
    index, docs = previous(root)
    today = dt.datetime.now(TAIPEI).date()
    last = calendar_day(index.get("as_of",str(today)))
    start = min(today-(DAYS-1)*ONE, last-ONE)
    full = not index.get("last_full_scan") or os.getenv("FULL_RESCAN") == "true"
    print("Full archive scan." if full else "Refreshing recent data.", flush=True)
    next_call = 0
    def fetch(label, path):
        nonlocal next_call
        time.sleep(max(0, next_call-time.monotonic()))
        next_call = time.monotonic()+0.7
        return request(label,path,token)
    result = snapshot(today, fetch, start, full)
    checked = str(today) if full else index["last_full_scan"]
    files = archive([*docs, result], today, checked)
    if full or "daily_gaps" not in index:
        # Retry short gaps separately in case a wide search missed records.
        retry = []
        for gap in files["summary.json"]["daily_gaps"]:
            if gap["days"] <= 31:
                retry.append(snapshot(calendar_day(gap["through"]),fetch,calendar_day(gap["from"]),
                                      allow_empty=True))
        if retry:
            files = archive([*docs, result, *retry],today,checked)
    save_files(root, files, (key,token))
    print("Archive ready.")

if __name__ == "__main__":
    try:
        main()
    except SyncError as exc:
        sys.exit(str(exc))
    except Exception:
        sys.exit("Unexpected response or local file error. Raw details suppressed for privacy.")
