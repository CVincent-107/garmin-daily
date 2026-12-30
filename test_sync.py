"""Offline tests, with synthetic responses only."""
import datetime as dt
import json
import runpy
from pathlib import Path
import unittest
import tempfile
from unittest.mock import patch

app = runpy.run_path(str(Path(__file__).with_name("sync.py")))
snapshot = app["snapshot"]
error = app["SyncError"]
end = dt.date(2026, 3, 30)

class Tests(unittest.TestCase):
    def test_gap(self):
        self.assertEqual(app["daily_gaps"]([{"date":"2024-02-28"},{"date":"2024-03-01"}]),
                         [{"from":"2024-02-29","through":"2024-02-29","days":1}])
        calls=[]
        def fetch(label,path):
            calls.append(label)
            self.assertIn("2024-02-29",path)
            return []
        leap=dt.date(2024,2,29)
        self.assertEqual(snapshot(leap,fetch,leap,allow_empty=True)["daily"],[])
        self.assertEqual(set(calls),{"Health","HRV","Sleep","Workouts"})

    def test_resume_after_gap_and_failure(self):
        # The next successful run should catch dates outside the rolling window.
        today = dt.datetime.now(app["TAIPEI"]).date()
        last = today - dt.timedelta(days=70)
        missing = str(last + dt.timedelta(days=3))
        seed = app["document"](last,last,[{"date":str(last),"steps":40}],[])
        old = app["archive"]([seed],last,str(last))
        def fake_request(label,path,token,**kwargs):
            if label == "Authentication":
                return "synthetic-access-token"
            if label == "Health":
                self.assertIn("startDate="+str(last-dt.timedelta(days=1)),path)
                return {"data":[{"calendarDate":missing,"totalSteps":8},
                                {"calendarDate":str(today),"totalSteps":22}]}
            return []
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            app["save_files"](root,old)
            environment={"GARMIN_PERSONAL_API_KEY":"synthetic-key","FULL_RESCAN":"false"}
            with patch.dict(app["os"].environ,environment), patch.object(app["time"],"sleep"), \
                 patch.dict(app["main"].__globals__,{"Path":lambda _:root,"request":fake_request}):
                app["main"]()
                index,docs=app["previous"](root)
                self.assertEqual(index["overall"]["daily_records"],3)
                self.assertEqual(index["last_full_scan"],str(last))
                self.assertEqual([row["date"] for doc in docs for row in doc["daily"]],[str(last),missing,str(today)])
                saved={p:p.read_bytes() for p in root.rglob("*.json")}
                def failed(label,path,token,**kwargs):
                    if label=="Sleep":
                        raise error("offline")
                    return "synthetic-access-token" if label=="Authentication" else []
                with patch.dict(app["main"].__globals__,{"request":failed}), self.assertRaises(error):
                    app["main"]()
                self.assertEqual(saved,{p:p.read_bytes() for p in root.rglob("*.json")})

    def test_monthly(self):
        daily = [{"date":"2024-02-29","steps":120}, {"date":"2025-12-31","steps":0,"hrv_ms":50}]
        same = {"date":"2025-12-31","sport":"cycling","duration_s":1800}
        old = app["document"]("2024-02-29","2025-12-31",daily,[same,same])
        new = app["document"]("2025-12-31","2026-01-30",[
            {"date":"2025-12-31","hrv_ms":54},{"date":"2026-01-30","steps":30}], [same])
        today=dt.date(2026,1,30)
        files=app["archive"]([old,old,new],today,str(today))
        self.assertEqual(files["2024/02.json"]["end_date"],"2024-02-29")
        self.assertEqual(files["2025/12.json"]["daily"],[{"date":"2025-12-31","steps":0,"hrv_ms":54}])
        self.assertEqual(files["latest.json"],files["garmin/latest.json"])
        self.assertEqual(files["latest.json"]["start_date"],"2026-01-01")
        self.assertEqual(len(files["latest.json"]["daily"]),1)
        total=files["summary.json"]["overall"]
        self.assertEqual(total["workouts"],2)
        self.assertEqual(total["duration_s"]["total"],3600)
        self.assertEqual(total["averages"]["steps"],{"mean":50,"days":3})
        with tempfile.TemporaryDirectory() as root:
            app["save_files"](Path(root),files)
            idx,docs=app["previous"](Path(root))
            self.assertEqual(files,app["archive"](docs+[new],today,idx["last_full_scan"]))

    def test_backfill(self):
        def fetch(label,path):
            if label=="Workouts":
                self.assertNotIn("startDate",path)
                return [{"startTimeLocal":"2012-01-01","activityId":9}]
            if label=="Sleep":
                return [{"calendarDate":"2016-02-29","sleepTimeSeconds":24000},
                        {"calendarDate":"2025-12-01","sleepTimeSeconds":25000}]
            return []
        doc=snapshot(end,fetch,full=True)
        self.assertEqual(len(doc["daily"]),2)
        self.assertEqual(len(doc["activities"]),1)

    def test_unsafe_archive(self):
        with self.assertRaises(error):
            app["archive"]([app["document"](end,end,[{"date":str(end),"name":"private"}],[])],end)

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
