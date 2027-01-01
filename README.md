# Peer-to-Peer File Sharing

CSC 4106 Parallel and Distributed Computing, Section A, Theme 3, Project 13

| Member | Student ID |
|---|---|
| Rozain Rajput | 23108134 |
| Saad Saleem | 23108129 |
| Muhammad Azaan | 23108119 |

A file is cut into chunks. The downloader fetches different chunks from several
peers at the same time over TCP, checks each one with SHA-256, and keeps going
when a peer drops out.

## What you need

- Python 3.10 or newer (Windows, macOS or Linux)
- matplotlib, only for drawing the charts: `pip install -r requirements.txt`

There is nothing to compile. The program itself uses only the standard library.
Run every command from this folder. On Windows use `python`, on macOS and Linux
use `python3`.

## 1. Tests

    python -m unittest -v

The main test downloads the same file with the serial baseline and with the
parallel version at p = 1, 2, 4, 8, 16, and compares the outputs byte by byte.

## 2. Live demo

    python demo.py

Opens http://127.0.0.1:8000. Press **Start download**, then **Add peer** or
**Kill** while it runs. Options: `--peers 4 --rate 5 --mb 150 --file movie.mp4`.

## 3. From the command line

Use one terminal for each program.

    python -m p2p.tracker
    python -m p2p.peer notes.pdf --port 9101
    python -m p2p.peer notes.pdf --port 9102
    python -m p2p.download notes.pdf

Useful options for `p2p.download`: `--serial` (baseline), `--max-peers 2`,
`--share` (upload to others while downloading). For `p2p.peer`: `--rate 5`
limits the upload to 5 MB/s.

## 4. Two or three laptops on the same Wi-Fi

Find the IP address of laptop A (`ipconfig` on Windows, `ip addr` on Linux,
`ipconfig getifaddr en0` on macOS). Suppose it is 192.168.1.10. All peers need
their own copy of the file.

    A:  python -m p2p.tracker --host 0.0.0.0
    A:  python -m p2p.peer notes.pdf --host 0.0.0.0 --tracker 192.168.1.10:9000
    B:  python -m p2p.peer notes.pdf --host 0.0.0.0 --tracker 192.168.1.10:9000
    C:  python -m p2p.download notes.pdf --tracker 192.168.1.10:9000

Use the real IP even on laptop A, not 127.0.0.1, because the tracker passes on
the address it sees. Allow Python through the firewall if Windows asks.
There is no password or encryption, so use this only on a network you trust.

## 5. Scalability study

    python -m bench.run_study           # full study, about 15 minutes
    python -m bench.run_study --quick   # small file, about 2 minutes
    python -m bench.plots               # results/tables.md and charts/*.png

Close other programs first and keep the laptop plugged in. Every benchmark run
also checks the SHA-256 of the downloaded file.

## Files

| Path | What it does |
|---|---|
| `p2p/protocol.py` | Message format over TCP |
| `p2p/manifest.py` | File description: size, chunk size, SHA-256 of every chunk |
| `p2p/tracker.py` | Directory of which peers have which file |
| `p2p/peer.py` | Server that sends chunks, with an upload limit |
| `p2p/scheduler.py` | Shared chunk queue. All locking between workers is here |
| `p2p/download.py` | Serial baseline and parallel downloader |
| `tests/test_p2p.py` | Correctness and failure tests |
| `bench/run_study.py` | Runs the experiments, writes `results/*.csv` |
| `bench/plots.py` | Computes S, E and Karp-Flatt, draws the charts |
| `bench/diagram.py` | Draws the design diagram in the report |
| `demo.py`, `demo.html`, `viz.js` | Live demo screen |
| `report/` | Project report (PDF) |

## Put it on GitHub

    git init -b main
    git add .
    git commit -m "Peer-to-peer file sharing, CSC 4106 Project 13"
    git remote add origin https://github.com/YOUR-NAME/p2p-file-sharing.git
    git push -u origin main
