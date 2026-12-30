# Garmin 每月運動與健康紀錄

[最近 30 天](latest.json) · [歷年摘要與月份索引](summary.json) · [每日同步狀態](https://github.com/CVincent-107/garmin-daily/actions/workflows/daily.yml)

每天台灣時間 **22:17** 由 GitHub Actions 更新。排程可能延後執行。最後一次成功更新的日期可查看 `summary.json` 的 `as_of`，最近一次完整回補的日期記在 `last_full_scan`。

## 如何查詢

| 要查的內容 | 檔案與欄位 |
| --- | --- |
| 近期狀態 | [latest.json](https://raw.githubusercontent.com/CVincent-107/garmin-daily/main/latest.json) 包含最近 30 個日曆日，含同步當天。原有 [garmin/latest.json](garmin/latest.json) 也會一起更新。 |
| 某個月份 | 依年份進入資料夾，再開啟月份檔案。例如 [2026/12.json](2026/12.json)。只有實際有紀錄的月份才會建立檔案。 |
| 長期變化 | [summary.json](https://raw.githubusercontent.com/CVincent-107/garmin-daily/main/summary.json) 的 `overall` 是全期統計，`months` 是每月統計，`file` 指向該月原始摘要。 |

使用 AI 分析時，先讀取月份索引，再依需要讀取月檔。最近 30 天與月檔會重疊，請勿將兩者相加。

`summary.json` 的 `daily_gaps` 列出第一筆和最後一筆健康紀錄之間缺少資料的日期區間。每次完整回補會對 31 天以內的缺口再查詢一次。查不到的日期不會補零。

## 指標與統計

- `daily` 按日期記錄步數、心率、睡眠、HRV、壓力、Body Battery、活動熱量與各強度運動分鐘數。每個日期最多一筆。
- `activities` 按當地日期記錄運動類型和數據。同一天可有多次運動。多項運動只計入主活動。
- 時間以秒、距離及爬升以公尺、功率以瓦、心率以每分鐘心跳次數、HRV 以毫秒表示。最新一天可能仍有未同步的資料。
- `averages` 每項都附上實際觀測天數 `days`。全期平均直接使用每日紀錄計算。缺少的值不當成零。運動時間與距離各自列出有該數值的運動筆數。

## 保存與回補

每天重查最近 30 天。若同步中斷超過 30 天，會往回補到上次成功日期的前一天。新數值會更新同日的健康欄位，保留先前已有但暫時缺少的欄位。同日運動按整天更新，若回傳筆數較少則保留舊版。此設計優先保留歷史，因此 Garmin 端的刪除不會自動清除所有舊紀錄。

完整回補會翻閱所有運動分頁，從 2000 年起查詢每日健康摘要，從 2014 年起查詢睡眠及 HRV。若找到更早的活動或每日紀錄，查詢範圍會向前延伸。僅能保存 Garmin Connect [Personal API](https://developer.garmin.com/gc-developer-program/personal/personal-faq/) 實際提供的欄位與日期。若後續補登較早資料，在 **Actions → Daily Garmin sync → Run workflow** 選擇 `main` 並勾選完整回補即可重新掃描。

本專案公開，歷史版本會留在 Git 紀錄中。匯出排除姓名、GPS、帳號與裝置識別碼、活動標題、備註和精確活動時間。密鑰只放在 GitHub Actions 的 `GARMIN_PERSONAL_API_KEY` secret。到期時請更新密鑰，並只授予可信任的人寫入權限。

離線測試可執行 `python3 -I -B test_sync.py`，使用模擬資料，不需要登入。
