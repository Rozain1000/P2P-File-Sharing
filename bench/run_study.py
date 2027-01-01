"""Runs every experiment in the report and writes the numbers to results/*.csv.

    python -m bench.run_study            full study, about 10 minutes
    python -m bench.run_study --quick    small files, about 1 minute

Then:  python -m bench.plots             tables (results/tables.md) and charts
"""
import argparse
import csv
import hashlib
import json
import os
import platform
import signal
import statistics
import threading
import time

from p2p import manifest as mf
from p2p.download import Downloader, serial_download

from .common import ROOT, PeerProcess, make_file

DATA = os.path.join(ROOT, "bench_data")
RESULTS = os.path.join(ROOT, "results")
OUT = os.path.join(DATA, "out.bin")


def save(name, rows):
    with open(os.path.join(RESULTS, name), "w", newline="") as f:
        w = csv.DictWriter(f, rows[0].keys())
        w.writeheader()
        w.writerows(rows)
    print(f"  saved results/{name}", flush=True)


def start_peers(path, rates, chunk_kb=1024):
    peers = [PeerProcess(path, r, chunk_kb) for r in rates]
    return [p.wait_ready() for p in peers]


def stop(peers):
    for p in peers:
        p.kill()


def cpu_ticks():
    """(busy, total) CPU time of the whole machine. Linux only."""
    try:
        with open("/proc/stat") as f:
            v = [int(x) for x in f.readline().split()[1:9]]
        return sum(v) - v[3] - v[4], sum(v)
    except (OSError, ValueError):
        return None


def timed(manifest, addrs, policy="dynamic", serial=False):
    """One download. Returns (seconds, downloader CPU seconds, machine busy %, d)."""
    cpu, before, d = time.process_time(), cpu_ticks(), None
    if serial:
        secs = serial_download(manifest, addrs[0], OUT)
    else:
        d = Downloader(manifest, OUT, addrs, policy=policy)
        secs = d.run()
    cpu, after = time.process_time() - cpu, cpu_ticks()
    busy = (100 * (after[0] - before[0]) / max(1, after[1] - before[1])
            if before else float("nan"))
    if mf.sha256_file(OUT) != manifest["sha256"]:      # not part of the timing
        raise SystemExit("downloaded file is wrong, results are not valid")
    return secs, cpu, busy, d


def scaling(name, path, rate, counts, reps):
    """T_p for a growing number of peers. p = peers = worker threads."""
    m = mf.build(path)
    rows = []
    peers = start_peers(path, [rate] * max(counts))
    addrs = [p.addr for p in peers]
    try:
        for rep in range(reps):        # one full sweep at a time, so that slow
            for p in [0] + counts:     # drift hits every p equally
                secs, cpu, busy, _ = timed(m, addrs[:max(p, 1)], serial=(p == 0))
                rows.append({"p": p or "serial", "rep": rep, "seconds": round(secs, 4),
                             "cpu_seconds": round(cpu, 4), "machine_busy_pct": round(busy, 1),
                             "mb": m["size"] / 1e6})
                print(f"  {name}: p={p or 'serial'} rep={rep} {secs:.2f}s", flush=True)
    finally:
        stop(peers)
    save(name + ".csv", rows)


def chunk_sizes(path, rate, p, sizes_kb, reps):
    rows = []
    for kb in sizes_kb:
        m = mf.build(path, kb * 1024)
        peers = start_peers(path, [rate] * p, kb)
        try:
            for rep in range(reps):
                secs, cpu, busy, _ = timed(m, [x.addr for x in peers])
                rows.append({"chunk_kb": kb, "chunks": len(m["hashes"]), "rep": rep,
                             "seconds": round(secs, 4), "cpu_seconds": round(cpu, 4)})
                print(f"  chunk={kb}KB {secs:.2f}s", flush=True)
        finally:
            stop(peers)
    save("chunk_size.csv", rows)


def policies(path, rates, reps):
    """Fixed split against shared queue when one peer is slow."""
    m = mf.build(path)
    rows = []
    peers = start_peers(path, rates)
    try:
        for policy in ("static", "dynamic"):
            for rep in range(reps):
                secs, _, _, d = timed(m, [x.addr for x in peers], policy)
                last = {}
                for t, kind, addr, _ in d.log:
                    if kind == "done":
                        last[addr] = t             # when this worker ran dry
                lam = max(last.values()) / statistics.mean(last.values())
                n = d.chunks_per_peer()
                rows.append({"policy": policy, "rep": rep, "seconds": round(secs, 4),
                             "imbalance": round(lam, 3),
                             "chunks_per_peer": " ".join(str(n.get(x.addr, 0)) for x in peers)})
                print(f"  {policy}: {secs:.2f}s lambda={lam:.2f}", flush=True)
    finally:
        stop(peers)
    save("policy.csv", rows)


def dropout(path, rate, p, reps):
    """One of p peers fails a third of the way in: killed, or frozen silently."""
    m = mf.build(path)
    rows = []
    fault_at = m["size"] / (rate * 1e6 * p) / 3
    kinds = ["none", "killed"] + (["frozen"] if hasattr(signal, "SIGSTOP") else [])
    for kind in kinds:
        for rep in range(reps):
            peers = start_peers(path, [rate] * p)
            victim = peers[0]
            hit = {}

            def fault():
                hit["t"] = time.perf_counter()
                if kind == "killed":
                    victim.proc.kill()
                else:
                    victim.proc.send_signal(signal.SIGSTOP)

            timer = threading.Timer(fault_at, fault)
            try:
                if kind != "none":
                    timer.start()
                secs, _, _, d = timed(m, [x.addr for x in peers])
            finally:
                timer.cancel()
                stop(peers)
            detect = refetch = None
            if kind != "none":
                t0 = hit["t"] - d.start_time
                lost = [(t, i) for t, k, a, i in d.log if k == "lost"]
                if lost:
                    detect = lost[0][0] - t0
                    refetch = next(t for t, k, _, i in d.log
                                   if k == "done" and i == lost[0][1]) - lost[0][0]
            rows.append({"fault": kind, "rep": rep, "seconds": round(secs, 4),
                         "fault_at": round(fault_at, 3),
                         "detect_ms": "" if detect is None else round(detect * 1000, 1),
                         "refetch_ms": "" if refetch is None else round(refetch * 1000, 1),
                         "chunks_retried": d.sched.retries})
            print(f"  fault={kind} {secs:.2f}s detect={detect}", flush=True)
    save("dropout.csv", rows)


def timeline(path, rate):
    """Live run: start with 2 peers, add 2 more, then kill 1."""
    from p2p.tracker import Tracker
    m = mf.build(path)
    unit = m["size"] / (rate * 1e6) / 14           # keeps the shape for any size
    tracker = Tracker(("127.0.0.1", 0)).start()
    where = f"127.0.0.1:{tracker.server_address[1]}"
    peers = [PeerProcess(path, rate, tracker=where).wait_ready() for _ in range(2)]
    d = Downloader(m, OUT, tracker=tracker.server_address)
    marks = []

    def script():
        for wait, what in ((unit * 0.9, "add"), (unit * 0.9, "add"), (unit * 1.3, "kill")):
            time.sleep(wait)
            if what == "add":
                peers.append(PeerProcess(path, rate, tracker=where).wait_ready())
            else:
                peers[0].kill()
            marks.append((time.perf_counter() - d.start_time, what))

    th = threading.Thread(target=script)
    try:
        th.start()
        d.run()
        th.join()
    finally:
        stop(peers)
        tracker.shutdown()
        tracker.server_close()
    if mf.sha256_file(OUT) != m["sha256"]:
        raise SystemExit("downloaded file is wrong")
    ids, begun, rows = {}, {}, []
    for t, kind, addr, i in d.log:
        if kind == "start":
            begun[i] = t
        if kind in ("done", "join", "dropped"):
            who = ids.setdefault(addr, len(ids) + 1)
            rows.append({"t": round(t, 4), "event": kind, "peer": who,
                         "begun": round(begun[i], 4) if kind == "done" else "",
                         "bytes": mf.chunk_length(m, i) if kind == "done" else 0})
    rows += [{"t": round(t, 4), "event": w, "peer": "", "begun": "", "bytes": 0} for t, w in marks]
    save("timeline.csv", sorted(rows, key=lambda r: r["t"]))


def machine():
    block = os.urandom(1 << 20)
    t = time.perf_counter()
    for _ in range(200):
        hashlib.sha256(block).digest()
    sha = 200 * len(block) / 1e6 / (time.perf_counter() - t)
    t = time.perf_counter()
    with open(OUT, "wb", buffering=0) as f:
        for _ in range(200):
            f.write(block)
    write = 200 * len(block) / 1e6 / (time.perf_counter() - t)
    name = platform.processor() or platform.machine()
    try:
        with open("/proc/cpuinfo") as f:
            name = next(x.split(":")[1].strip() for x in f if x.startswith("model name"))
    except (OSError, StopIteration):
        pass
    return {"cpu": name, "cores": os.cpu_count(), "system": platform.platform(),
            "python": platform.python_version(), "sha256_mb_s": round(sha),
            "file_write_mb_s": round(write), "date": time.strftime("%Y-%m-%d")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--only", default="", help="limited,unlimited,chunk,policy,dropout,timeline")
    a = ap.parse_args()
    os.makedirs(DATA, exist_ok=True)
    os.makedirs(RESULTS, exist_ok=True)
    q = a.quick
    rate, reps = 10, 2 if q else 5     # MB/s per peer: an 80 Mbit/s uplink
    small = make_file(os.path.join(DATA, "study.bin"), 40 if q else 256)
    want = set(a.only.split(",")) if a.only else None
    info = dict(machine(), quick=q, peer_rate_mb_s=rate, reps=reps)
    if want is None:
        with open(os.path.join(RESULTS, "machine.json"), "w") as f:
            json.dump(info, f, indent=2)
    print(info)

    def run(key, fn, *args):
        if want is None or key in want:
            print(f"[{key}]", flush=True)
            fn(*args)

    counts = [1, 2, 4, 8, 16] if q else [1, 2, 4, 8, 16, 32, 64]
    run("limited", scaling, "scaling_limited", small, rate, counts, reps)
    run("unlimited", scaling, "scaling_unlimited", small, 0, [1, 2, 4, 8, 16], reps)
    run("chunk", chunk_sizes, small, rate, 8, [64, 256, 1024, 4096, 16384, 32768], reps)
    run("policy", policies, small, [rate, rate, rate, rate / 4], reps)
    run("dropout", dropout, small, rate, 4, reps)
    run("timeline", timeline, make_file(os.path.join(DATA, "timeline.bin"),
                                       100 if q else 384), rate)
    os.remove(OUT)


if __name__ == "__main__":
    main()
