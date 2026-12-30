"""Offline tests, with synthetic responses only."""
import datetime as dt
import json
import runpy
from pathlib import Path
import unittest

app = runpy.run_path(str(Path(__file__).with_name("sync.py")))
snapshot = app["snapshot"]
error = app["SyncError"]
end = dt.date(2026, 3, 30)

class Tests(unittest.TestCase):
    def test_v2_health(self):
        values = app["pick"]({"movement": {"steps": {"value": 1234}}, "heartRate": {"restingValue": 55},
                              "stress": {"avgLevel": 17}, "bodyBattery": {"maxValue": 85, "minValue": 28},
                              "intensityMinutes": {"moderate": 30}}, app["HEALTH_FIELDS"])
        self.assertEqual(values, dict(steps=1234, resting_hr_bpm=55, stress_avg=17,
                                     body_battery_high=85, body_battery_low=28, moderate_min=30))

    def test_export(self):
        def fetch(label, path):
            if label == "Health":
                return {"data": [{"calendarDate": "2026-03-01", "totalSteps": 0, "restingHeartRate": 54,
                                   "averageStressLevel": -1, "userProfileId": 123, "displayName": "private"},
                                  {"calendarDate": "2026-03-30", "totalSteps": 7821, "bodyBatteryHighestValue": 83}]}
            if label == "HRV":
                return {"hrvSummaries": [{"calendarDate": "2026-03-01", "lastNightAvg": 55}]}
            if label == "Sleep":
                return [{"calendarDate": None}, {"calendarDate": "2026-03-01", "sleepTimeSeconds": 28080,
                         "sleepScores": {"overall": {"value": 76}}}]
            item = {"activityId": 123, "activityName": "private", "startTimeLocal": "2026-03-15 17:31:00",
                    "startLatitude": 25.123, "activityType": {"typeKey": "trail_running"},
                    "duration": 1426, "distance": 3450}
            return [item, item, dict(item, activityId=124, parentId=123), dict(item, activityId=125, startTimeLocal="2025-01-01")]
        result = snapshot(end, fetch)
        self.assertEqual(result["start_date"], "2026-03-01")
        self.assertEqual(result["daily"], [
            dict(date="2026-03-01", steps=0, resting_hr_bpm=54, hrv_ms=55, sleep_s=28080, sleep_score=76),
            dict(date="2026-03-30", steps=7821, body_battery_high=83)])
        self.assertEqual(result["activities"], [dict(date="2026-03-15", sport="trail_running", duration_s=1426, distance_m=3450)])
        for forbidden in ("private", "17:31", "123", "Latitude", "userProfileId"):
            self.assertNotIn(forbidden, json.dumps(result))

    def test_paging(self):
        def fetch(label, path):
            if label != "Workouts":
                return []
            return [{"activityId": i, "startTimeLocal": "2026-03-01"} for i in
                    (range(100) if "start=0&" in path else [100])]
        self.assertEqual(len(snapshot(end, fetch)["activities"]), 101)

    def test_reject(self):
        for payload in ([], {"unexpected": True}, [{"calendarDate": "invalid", "totalSteps": 5}]):
            with self.assertRaises(error):
                snapshot(end, lambda *_: payload)

if __name__ == "__main__":
    unittest.main()
