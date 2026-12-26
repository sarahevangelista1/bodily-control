#!/usr/bin/env python3
"""
Draw a run log.

    python3 plot_run.py runs/strain_vs_still_01/log.csv

Makes a two-panel figure next to the log: the photodiode signal from both
chambers (the biofilm growth curve) and the chamber temperature. If the log was
made in simulate mode the figure is stamped SIMULATED, so a picture of invented
data can never be passed off as a measurement.

Needs matplotlib: pip install matplotlib
"""

import csv
import os
import sys


def read_log(path):
    simulated = False
    rows = []
    with open(path, newline="", encoding="utf-8") as handle:
        for row in csv.reader(handle):
            if not row:
                continue
            if row[0].startswith("#"):
                if "SIMULATED" in ",".join(row):
                    simulated = True
                continue
            if row[0] == "elapsed_s":
                continue
            rows.append(row)
    return rows, simulated


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 1
    path = argv[1]
    rows, simulated = read_log(path)
    if not rows:
        print("No readings in %s" % path)
        return 1

    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib is not installed. Run: pip install matplotlib")
        return 1

    hours = [float(r[0]) / 3600.0 for r in rows]
    temp = [float(r[1]) for r in rows]
    pd_a = [float(r[2]) for r in rows]
    pd_b = [float(r[3]) for r in rows]

    fig, (top, bottom) = plt.subplots(2, 1, figsize=(8, 6), sharex=True,
                                      gridspec_kw={"height_ratios": [2, 1]})

    top.plot(hours, pd_a, label="chamber A - breathing, 10% at 15 cycles/min")
    top.plot(hours, pd_b, label="chamber B - still")
    top.set_ylabel("transmitted light (ADC counts)")
    top.set_title("Simulated 48-hour run: control program output, both chambers")
    top.legend(loc="upper right", fontsize=9)
    top.grid(alpha=0.3)

    bottom.plot(hours, temp, color="tab:red")
    bottom.axhline(37, linestyle="--", linewidth=0.8, color="grey")
    bottom.set_ylabel("temperature (C)")
    bottom.set_xlabel("time (hours)")
    bottom.grid(alpha=0.3)

    if simulated:
        fig.text(0.5, 0.5, "SIMULATED", fontsize=60, color="grey",
                 alpha=0.18, ha="center", va="center", rotation=30)
        fig.text(0.5, 0.01,
                 "Simulated sensor input, no hardware. Demonstrates the control "
                 "and logging software, not biofilm data.",
                 ha="center", fontsize=8, color="grey")

    out = os.path.join(os.path.dirname(path) or ".", "run_plot.png")
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(out, dpi=150)
    print("Wrote %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
