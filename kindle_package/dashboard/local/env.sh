#!/usr/bin/env sh
# Kindle dashboard settings (runs on the Kindle). v5.0.0

# Used to check Wi-Fi is up before downloading.
export WIFI_TEST_IP=${WIFI_TEST_IP:-1.1.1.1}

# Must be a valid IANA zone name; next-wakeup uses it to read the schedule.
export TIMEZONE=${TIMEZONE:-"Australia/Perth"}

# Cron expression (minute hour day month weekday), in the TIMEZONE above.
# "10,40 5-21 * * *" = at :10 and :40 past every hour from 5am to 9:40pm.
# GitHub publishes a fresh image at roughly :05 and :35, so this picks it up.
# Hourly instead (longer battery life):  "10 5-21 * * *"
export REFRESH_SCHEDULE=${REFRESH_SCHEDULE:-"10,40 5-21 * * *"}

# A full (flashing) e-ink refresh every Nth update clears ghosting.
export FULL_DISPLAY_REFRESH_RATE=${FULL_DISPLAY_REFRESH_RATE:-3}

# If the next wake-up is further away than this many seconds (i.e. overnight),
# show sleeping.png instead of refreshing and sleep until morning.
export SLEEP_SCREEN_INTERVAL=3600

export LOW_BATTERY_REPORTING=false
export LOW_BATTERY_THRESHOLD_PERCENT=10
