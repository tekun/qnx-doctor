#!/usr/bin/env bash
# End-to-end evidence run on a real QNX SDP 8.0 install (Linux/WSL/macOS host).
#
#   source ~/qnx800/qnxsdp-env.sh
#   ./scripts/qemu-smoke.sh                  # build-only checks
#   VM=root@192.168.122.10 ./scripts/qemu-smoke.sh   # + deploy and run on a QNX 8.0 QEMU VM
#
# Start the VM first, e.g.:  mkdir -p ~/qnxvm && cd ~/qnxvm && mkqnximage --type=qemu --arch=x86_64 --run
# Everything is logged to evidence/ (commit it: it is the proof that the tool works on QNX 8.0).
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
EV="$ROOT/evidence"; mkdir -p "$EV"
QD="python3 -m qnx_doctor"
cd "$ROOT"
log() { echo "== $*" | tee -a "$EV/smoke.log"; }

log "toolchain"; (qcc -V 2>&1 | head -20; echo "QNX_HOST=$QNX_HOST"; echo "QNX_TARGET=$QNX_TARGET") | tee "$EV/toolchain.txt"

log "1. generated skeletons must lint clean AND build with qcc for QNX 8.0"
rm -rf /tmp/qd-smoke && mkdir -p /tmp/qd-smoke
for k in ipc resmgr ist; do
  $QD new $k demo$k -o /tmp/qd-smoke/$k >/dev/null
  $QD lint /tmp/qd-smoke/$k | tail -1 | tee -a "$EV/smoke.log"
  make -C /tmp/qd-smoke/$k 2>&1 | tee "$EV/build-$k.log" | tail -3
done
file /tmp/qd-smoke/*/build/x86_64/* | tee "$EV/file-types.txt"

log "2. legacy 7.1 code: qcc errors explained by qnx-doctor"
make -C examples/legacy71 -k CC="qcc -Vgcc_ntox86_64" > "$EV/legacy71-build.log" 2>&1
$QD buildlog "$EV/legacy71-build.log" | tee "$EV/legacy71-buildlog-explained.txt"
$QD report examples/legacy71 -o "$EV/legacy71-migration-report.md"

log "3. ported example builds for QNX 8.0"
make -C examples/ported80 2>&1 | tee "$EV/ported80-build.log" | tail -3
make -C examples/deadlock_demo 2>&1 | tee "$EV/deadlock-build.log" | tail -2

if [ -n "${VM:-}" ]; then
  log "4. deploy + run on $VM"
  scp /tmp/qd-smoke/*/build/x86_64/* examples/ported80/sensor_server examples/ported80/sensor_client examples/deadlock_demo/deadlock "$VM:/tmp/"
  # background processes write to files so the ssh session can close
  ssh "$VM" 'uname -a; /tmp/demoipc_server >/tmp/srv.log 2>&1 & sleep 1;
             /tmp/demoipc_client watch >/tmp/watch.log 2>&1 & sleep 1;
             /tmp/demoipc_client set 42; sleep 1; /tmp/demoipc_client get; cat /tmp/srv.log /tmp/watch.log' 2>&1 | tee "$EV/run-ipc.txt"
  ssh "$VM" '/tmp/demoresmgr_resmgr >/tmp/rm.log 2>&1 & sleep 1; echo "written from host" > /dev/demoresmgr; cat /dev/demoresmgr' 2>&1 | tee "$EV/run-resmgr.txt"
  ssh "$VM" '/tmp/demoist_drv --simulate >/tmp/ist.log 2>&1 & sleep 3; slay -f demoist_drv; cat /tmp/ist.log' 2>&1 | tee "$EV/run-ist.txt"
  ssh "$VM" '/tmp/deadlock nav >/dev/null 2>&1 & /tmp/deadlock hmi >/dev/null 2>&1 & sleep 3; echo started' 2>&1 | tee "$EV/run-deadlock.txt"
  log "5. live diagnostics through ssh (should report the nav<->hmi deadlock)"
  $QD pidin --ssh "$VM" | tee "$EV/pidin-live.txt"
  $QD slog2 --ssh "$VM" | tee "$EV/slog2-live.txt"
  ssh "$VM" pidin > "$EV/pidin-raw.txt"; ssh "$VM" slog2info > "$EV/slog2info-raw.txt"
fi
[ -n "${VM:-}" ] && ssh "$VM" 'slay -f deadlock demoipc_server demoipc_client demoresmgr_resmgr' >/dev/null 2>&1
log "done - see $EV"
