#!/usr/bin/env bash
# Run JMeter headless with resource safeguards for the small dev VM:
#   capped heap, lowered CPU priority, hard wall-clock timeout, and a watchdog that kills the run if free RAM drops too low.
# Usage: tests/load/run_jmeter_safe.sh <out_dir> [extra -J props...]     e.g.  -JTHREADS=50 -JDURATION=600 -JPORT=8010
set -u
OUT="${1:?out dir}"; shift
JM="${JMETER_HOME:-$HOME/tools/apache-jmeter-5.6.3}"
PLAN="$(cd "$(dirname "$0")" && pwd)/jmeter_plan.jmx"
MIN_FREE_MB="${MIN_FREE_MB:-1500}"; MAX_SECONDS="${MAX_SECONDS:-1500}"
mkdir -p "$OUT"; rm -rf "$OUT/report" "$OUT/results.jtl"
export HEAP="-Xms128m -Xmx768m"
nice -n 10 timeout --signal=TERM "$MAX_SECONDS" "$JM/bin/jmeter" -n -t "$PLAN" -l "$OUT/results.jtl" -j "$OUT/jmeter.log" \
  -Jjmeter.save.saveservice.output_format=csv "$@" > "$OUT/console.log" 2>&1 &
JPID=$!
: > "$OUT/memwatch.log"; ABORTED=0
while kill -0 "$JPID" 2>/dev/null; do
  AVAIL=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo)
  echo "$(date +%s) avail_mb=$AVAIL" >> "$OUT/memwatch.log"
  if [ "$AVAIL" -lt "$MIN_FREE_MB" ]; then echo "ABORT: available RAM ${AVAIL} MB < ${MIN_FREE_MB} MB" | tee -a "$OUT/memwatch.log"; pkill -TERM -P $$ -f jmeter 2>/dev/null; kill -TERM "$JPID" 2>/dev/null; ABORTED=1; break; fi
  sleep 5
done
wait "$JPID" 2>/dev/null; RC=$?
echo "jmeter_exit=$RC aborted_by_watchdog=$ABORTED" | tee -a "$OUT/memwatch.log"
[ -s "$OUT/results.jtl" ] && nice -n 10 "$JM/bin/jmeter" -g "$OUT/results.jtl" -o "$OUT/report" >> "$OUT/console.log" 2>&1
exit $RC
