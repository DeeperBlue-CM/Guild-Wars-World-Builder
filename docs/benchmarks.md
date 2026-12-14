# World Recorder · pipeline benchmarks

**14 December 2026 · synthetic only.** These figures measure GWWB's own work per sample: building the scene, profile checks, delta encoding, validation, journal append and fsync. They do **not** include reading the game through Py4GW, which is the larger unknown. They cannot by themselves justify a sampling rate.

## Method

```sh
python -B tools/py4gw/benchmark_world.py --agents 60 150 300 --rates 2 10 20 --seconds 60
```

- Interpreter: CPython 3.13.0, 32-bit, the host's interpreter architecture. Windows 11, local drive (type not recorded). One run per configuration; expect a few percent of noise.
- Each configuration simulates 60 seconds of play on a fake clock. All agents are enemies with a profile. Two thirds move every sample, one in five changes health every second and one in seven toggles attacking. No events are emitted. This is a heavier change rate than a quiet town and lighter than a fight with many events.
- `encode` covers the profile book, scene validation and delta encoding. In game it runs on the host thread. `write` is one journal append with fsync, measured directly; in game it runs on the single background worker.
- `host_thread_share` = encode time per second of play. At 60 frames per second the host has about 16.7 ms per frame for everything.

## Results

| Agents | Rate | Encode p50 / p95 / max (ms) | Host thread share | Write p95 (ms) | Size per minute |
| ---: | ---: | --- | ---: | ---: | ---: |
| 60 | 2 Hz | 2.4 / 2.8 / 3.3 | 0.5 % | 0.5 | 0.23 MB |
| 60 | 10 Hz | 2.4 / 2.7 / 4.0 | 2.5 % | 0.5 | 0.87 MB |
| 60 | 20 Hz | 2.4 / 2.8 / 4.7 | 4.9 % | 0.5 | 1.66 MB |
| 150 | 2 Hz | 5.9 / 6.9 / 8.8 | 1.2 % | 0.6 | 0.57 MB |
| 150 | 10 Hz | 6.2 / 10.5 / 14.2 | 7.0 % | 0.8 | 2.15 MB |
| 150 | 20 Hz | 6.2 / 9.5 / 13.7 | 13.4 % | 0.7 | 4.11 MB |
| 300 | 2 Hz | 12.4 / 14.4 / 16.4 | 2.5 % | 0.7 | 1.15 MB |
| 300 | 10 Hz | 11.8 / 16.1 / 23.8 | 12.3 % | 0.7 | 4.30 MB |
| 300 | 20 Hz | 12.1 / 16.9 / 23.0 | 25.4 % | 0.7 | 8.25 MB |

Disk writes stay below 1 ms at p95 and under 1 % of the worker's time in every case. Encoding dominates.

## Reading

- **2 Hz stays the default.** Its cost is small up to 300 agents, but one sample with 300 agents takes about 12 ms on the host thread. That is most of a 60 fps frame and could be visible as a short hitch twice a second in a crowded scene.
- **10 Hz is plausible below about 100 agents** once host read time is known. It multiplies file size by about 4.
- **20 Hz is not recommended.** Above 150 agents it uses more than a tenth of the host thread for GWWB alone.
- Size is linear in moving agents. A one-hour 2 Hz session with 60 agents is about 14 MB.

## Next measurements

1. Host read time per sample in game, per population, from the field test's **slowest sample** value and a dedicated timing build. Only then choose a rate.
2. Move delta encoding off the host thread: read plain values on the host thread, then validate and encode on the worker. This would cut the per-sample hitch roughly to the read time. It needs a design review because validation currently happens before handing data over.
3. Repeat with a quiet scene (few moving agents) and with the 300-per-group cap reached.
