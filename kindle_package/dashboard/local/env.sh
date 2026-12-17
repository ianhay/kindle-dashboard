#!/usr/bin/env sh
# Kindle dashboard settings (runs on the Kindle). v5.0.0

# Used to check Wi-Fi is up before downloading.
export WIFI_TEST_IP=${WIFI_TEST_IP:-1.1.1.1}

# Must be a valid IANA zone name; next-wakeup uses it to read the schedule.
export TIMEZONE=${TIMEZONE:-"Australia/Perth"}

# Cron expression (minute hour day month weekday), in the TIMEZONE above.
# "10 5,7,9,11,13,15,17,19,21 * * *" = at :10 past 5, 7, 9 ... 21 (every 2 hours).
# GitHub's scheduled renders arrive only every few hours, so waking more often
# just re-downloads the same image and wastes battery.
# NOTE: next-wakeup does NOT understand step syntax such as "5-21/2"; it crashes and the
# Kindle then sleeps with no alarm. List the hours (or use plain ranges and commas).
# More frequent:  "10,40 5-21 * * *"  (twice an hour)   or  "10 5-21 * * *"  (hourly)
export REFRESH_SCHEDULE=${REFRESH_SCHEDULE:-"10 5,7,9,11,13,15,17,19,21 * * *"}

# A full (flashing) e-ink refresh every Nth update clears ghosting.
export FULL_DISPLAY_REFRESH_RATE=${FULL_DISPLAY_REFRESH_RATE:-3}

# If the next wake-up is further away than this many seconds (i.e. overnight),
# show sleeping.png ("Good night") instead of refreshing and sleep until morning.
# MUST be larger than the longest gap in the daytime schedule above: with wakes
# every 2 h (7200 s) a value of 3600 would show "Good night" at every wake-up.
# 10800 (3 h) shows it only for the 9:10pm -> 5:10am gap.
export SLEEP_SCREEN_INTERVAL=10800

export LOW_BATTERY_REPORTING=false
export LOW_BATTERY_THRESHOLD_PERCENT=10
