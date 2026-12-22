#!/usr/bin/env bash
# install_analysis_worker_gps3.sh -- run `bernese-analysis-worker run` as a system
# service on gps3, so queued raw-to-RINEX conversions are carried out.
#
# Run:   sudo bash /home/gps3/repos/movefaults_clean/scripts/sudo/install_analysis_worker_gps3.sh > ~/analysis_worker_setup.log 2>&1
# Undo:  sudo bash <same path> --undo > ~/analysis_worker_undo.log 2>&1
#
# What it does:
#   A system service, bernese-analysis-worker, running as gps3 from the production
#   checkout ~/repos/mf_run (its own venv; nothing is synced or installed). It
#   sources ~/BERN54/LOADGPS.setvar for $D. Restarts on failure and at boot.
#   Running this again after new code is checked out there restarts it on that code.
#
#   Raw files sent to the console are kept for good, so they go on the 20 TB archive
#   disk, not the system disk: /srv/gnss-archive/raw-uploads (made if missing, owned by
#   gps3), with <state>/uploads a link to it. The console and the worker both follow the
#   link. Nothing already on the archive disk is touched.
#
# What it does NOT do:
#   - touch bernese-worker or a Bernese run. It never takes the BPE lock, and runs
#     at low priority (Nice=10).
#   - convert anything by itself. A person queues each job.
#   - delete or move a raw file, here or with --undo. If <state>/uploads already holds
#     files in a real folder, it stops and says so.
#
# Stopping it is quick: a running conversion is ended and recorded as interrupted
# (it has changed nothing outside its own folder), and an accept finishes its days.
set -euo pipefail

NAME=bernese-analysis-worker
UNIT=/etc/systemd/system/$NAME.service
RUN_CHECKOUT=/home/gps3/repos/mf_run
WORKER_BIN=$RUN_CHECKOUT/.venv/bin/$NAME
SETVAR=/home/gps3/BERN54/LOADGPS.setvar
STATE=/home/gps3/.local/state/bernese-workflow/analysis
ARCHIVE_DISK=/srv/gnss-archive
RAW=$ARCHIVE_DISK/raw-uploads

[ "$(id -u)" -eq 0 ] || { echo "FATAL: run with sudo" >&2; exit 1; }
echo "== $(date -Is) $0 $*"

if [ "${1:-}" = "--undo" ]; then
  systemctl disable --now "$NAME" 2>&1 || true
  rm -f "$UNIT"; systemctl daemon-reload
  echo "== removed; $STATE and $RAW are left as they were"
  exit 0
fi
[ $# -eq 0 ] || { echo "FATAL: unknown argument $1" >&2; exit 1; }

[ -x "$WORKER_BIN" ] || { echo "FATAL: $WORKER_BIN missing: check out new code in $RUN_CHECKOUT and run uv sync --all-extras there first" >&2; exit 1; }
[ -r "$SETVAR" ] || { echo "FATAL: $SETVAR not readable" >&2; exit 1; }
echo "== production checkout: $(sudo -u gps3 -H git -C "$RUN_CHECKOUT" log --oneline -1)"

# Checked first: made while the disk is not mounted, the folder would sit on the system
# disk, hidden once the real one is back.
mountpoint -q "$ARCHIVE_DISK" || { echo "FATAL: $ARCHIVE_DISK is not mounted" >&2; exit 1; }
as_gps3() { sudo -u gps3 -H "$@"; }
as_gps3 mkdir -p "$RAW" "$STATE"
if [ -L "$STATE/uploads" ]; then
  [ "$(readlink "$STATE/uploads")" = "$RAW" ] || { echo "FATAL: $STATE/uploads links to $(readlink "$STATE/uploads"), not $RAW" >&2; exit 1; }
elif [ -d "$STATE/uploads" ] && ! as_gps3 rmdir "$STATE/uploads"; then
  echo "FATAL: $STATE/uploads holds raw files. Copy them to $RAW, check the copies, then run this again" >&2; exit 1
fi
[ -L "$STATE/uploads" ] || as_gps3 ln -s "$RAW" "$STATE/uploads"
echo "== raw files are kept in $(readlink -f "$STATE/uploads"): $(df -h --output=avail "$RAW" | tail -1 | tr -d ' ') free"

cat > "$UNIT" <<EOF
[Unit]
Description=Bernese analysis worker (queued raw-to-RINEX conversions; no BPE)
After=local-fs.target
# Both disks are nofail, so local-fs.target does not wait for them. Started first, the
# worker would refuse a waiting accept because \$D is not there. After= only orders: if a
# disk is really missing, the worker still starts, and conversions still run.
After=home-gps3-GPSDATA.mount srv-gnss\x2darchive.mount

[Service]
User=gps3
Group=gps3
WorkingDirectory=$RUN_CHECKOUT
ExecStart=/bin/bash -c 'set -a; . $SETVAR; set +a; exec $WORKER_BIN run'
Restart=on-failure
RestartSec=30
Nice=10
KillMode=mixed
TimeoutStopSec=90
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable "$NAME"
systemctl restart "$NAME"

# Checked twice: a worker that dies on start shows a pid for a moment, then waits
# RestartSec=30 with MainPID=0.
sleep 5
first=$(systemctl show -p MainPID --value "$NAME")
sleep 10
again=$(systemctl show -p MainPID --value "$NAME")
systemctl --no-pager status "$NAME" | head -10 || true
journalctl -u "$NAME" --no-pager -n 20 || true
if [ "$first" = 0 ] || [ "$first" != "$again" ]; then
  echo "FATAL: the worker did not stay up (pid $first, now $again)" >&2; exit 1
fi
echo "== up: pid $again"
sudo -u gps3 -H "$WORKER_BIN" list || echo "WARNING: $NAME list failed"
