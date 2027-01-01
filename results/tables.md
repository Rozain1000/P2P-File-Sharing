# Results

Machine: cpu = Intel(R) Xeon(R) Processor @ 2.80GHz, cores = 2, system = Linux-6.18.44-fc-v5796-x86_64-with-glibc2.39, python = 3.13.18, sha256_mb_s = 401, file_write_mb_s = 4842, date = 2026-12-30, quick = False, peer_rate_mb_s = 10, reps = 5

### Peers limited to 10 MB/s each

Serial baseline: 25.582 s. Knee (peak of S x E): p = 32

| p | T_p (s) | Throughput (MB/s) | Speedup S | Efficiency E | Karp-Flatt e | S x E | Downloader CPU % | Machine busy % | Spread % |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 25.582 | 10.0 | 1.00 | 1.000 | - | 1.00 | 4 | 3 | 0.0 |
| 2 | 12.790 | 20.0 | 2.00 | 1.000 | -0.0001 | 2.00 | 7 | 5 | 0.0 |
| 4 | 6.393 | 40.0 | 4.00 | 1.000 | -0.0001 | 4.00 | 14 | 9 | 0.0 |
| 8 | 3.242 | 79.0 | 7.89 | 0.986 | 0.0020 | 7.78 | 28 | 19 | 0.1 |
| 16 | 1.671 | 153.2 | 15.31 | 0.957 | 0.0030 | 14.65 | 53 | 33 | 0.2 |
| 32 | 0.902 | 283.8 | 28.36 | 0.886 | 0.0041 | 25.14 | 100 | 57 | 4.3 |
| 64 | 0.693 | 369.5 | 36.92 | 0.577 | 0.0116 | 21.30 | 134 | 74 | 8.7 |

### No upload limit

Serial baseline: 0.888 s. Knee (peak of S x E): p = 2

| p | T_p (s) | Throughput (MB/s) | Speedup S | Efficiency E | Karp-Flatt e | S x E | Downloader CPU % | Machine busy % | Spread % |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 0.888 | 288.2 | 1.00 | 1.000 | - | 1.00 | 89 | 48 | 1.4 |
| 2 | 0.452 | 566.0 | 1.96 | 0.982 | 0.0185 | 1.93 | 172 | 77 | 2.3 |
| 4 | 0.467 | 548.4 | 1.90 | 0.476 | 0.3674 | 0.91 | 171 | 78 | 3.4 |
| 8 | 0.470 | 544.1 | 1.89 | 0.236 | 0.4625 | 0.45 | 170 | 77 | 5.4 |
| 16 | 0.476 | 537.3 | 1.86 | 0.117 | 0.5056 | 0.22 | 170 | 77 | 9.0 |

### Chunk size (p = 8)

| Chunk | Chunks | T (s) | Downloader CPU (s) |
|---|---|---|---|
| 64 KiB | 3907 | 3.190 | 1.46 |
| 256 KiB | 977 | 3.196 | 0.99 |
| 1 MiB | 245 | 3.240 | 0.88 |
| 4 MiB | 62 | 3.409 | 0.88 |
| 16 MiB | 16 | 3.659 | 0.86 |
| 32 MiB | 8 | 3.692 | 0.86 |

### Fixed split against shared queue (4 peers, peer 4 is four times slower)

| Policy | T (s) | Imbalance T_max / T_avg | Chunks per peer |
|---|---|---|---|
| static | 25.57 | 2.29 | 62 61 61 61 |
| dynamic | 7.96 | 1.01 | 75 76 75 19 |

### One of 4 peers fails a third of the way in

| Fault | T (s) | Time to notice (ms) | Chunk re-fetched after (ms) | Chunks retried |
|---|---|---|---|---|
| none | 6.39 | - | - | 0.0 |
| killed | 7.85 | 0.7 | 159.2 | 1.0 |
| frozen | 7.85 | 5001.7 | 191.0 | 1.0 |
