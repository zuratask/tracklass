# Trackclass

GeoVision HTTP alarm receiver (`/SendAlarmData`) with people counting, class schedule cards, live attendance, and saved session rows.

## Run

```bash
python3 app.py
```

Configure optional environment variables (see `gv-receiver.service` example): `GV_RECEIVER_LISTEN`, `GV_RECEIVER_PORT`, `GV_RECEIVER_SCHEDULE_TZ`.

## Camera

Point the device HTTP notification URL to:

`http://<host>:8765/SendAlarmData`
