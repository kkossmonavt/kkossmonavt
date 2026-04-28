#!/bin/bash
cd /home/user/kkossmonavt
while true; do
    .venv/bin/python -m bot.main >> bot.log 2>&1
    echo "$(date): Bot crashed, restarting in 5s..." >> bot.log
    sleep 5
done
