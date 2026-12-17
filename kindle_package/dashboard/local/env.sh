#!/usr/bin/env sh
# Kindle dashboard settings (runs on the Kindle). v5.0.0

# Used to check Wi-Fi is up before downloading.
export WIFI_TEST_IP=${WIFI_TEST_IP:-1.1.1.1}

# Must be a valid IANA zone name; next-wakeup uses it to read the schedule.
export TIMEZONE=${TIMEZONE:-"Australia/Perth"}

# Cron expression (minute hour day month weekday), in the TIMEZONE above.
# "10 5-21/2 * * *" = at :10 past 5, 7, 9 ... 21 (5:10am to 9:10pm, every 2 hours).
# GitHub's scheduled renders arrive only every few hours, so waking more often
# just re-downloads the same image and wastes battery.
# More frequent:  "10,40 5-21 * * *"  (twice an hour)   or  "10 5-21 * * *"  (hourly)
export REFRESH_SCHEDULE=${REFRESH_SCHEDULE:-"10 5-21/2 * * *"}

# A full (flashing) e-ink refresh every Nth update clears ghosting.
export FULL_DISPLAY_REFRESH_RATE=${FULL_DISPLAY_REFRESH_RATE:-3}

# If the next wake-up is further away than this many seconds (i.e. overnight),
# show sleeping.png instead of refreshing and sleep until morning.
export SLEEP_SCREEN_INTERVAL=3600

export LOW_BATTERY_REPORTING=false
export LOW_BATTERY_THRESHOLD_PERCENT=10
