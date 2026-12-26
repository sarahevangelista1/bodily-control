#!/usr/bin/env python3
"""
Bodily - run controller.

This is the program a scientist actually runs. It reads a recipe file, holds
the chamber at the conditions the recipe asks for, captures images on the
schedule the recipe asks for, and writes every reading to a CSV file.

    python3 bodily_run.py ../recipes/strain_vs_still.yaml --simulate --speed 600
    python3 bodily_run.py ../recipes/strain_vs_still.yaml --port /dev/ttyACM0

With --simulate there is no board, no camera and no chamber: the sensor
readings are invented by hardware.FakeBoard so the whole program can be run and
checked with no hardware. Every file written in that mode says 'simulated' in
its header, so simulated output can never be mistaken for data.
"""

import argparse
import csv
import os
import sys
import time

import camera
import hardware
import recipe as recipe_module


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Run a Bodily experiment from a recipe file.")
    p.add_argument("recipe", help="path to the run recipe")
    p.add_argument("--simulate", action="store_true",
                   help="run with a fake board and no hardware")
    p.add_argument("--port", help="serial port of the Arduino, e.g. /dev/ttyACM0 or COM3")
    p.add_argument("--speed", type=float, default=1.0,
                   help="simulated time multiplier, e.g. 600 runs 10 minutes per second")
    p.add_argument("--out", default="runs", help="directory for the log and images")
    p.add_argument("--dry-run", action="store_true",
                   help="check the recipe and print the plan, then stop")
    return p.parse_args(argv)


def describe(plan):
    """A plain-English summary, printed before anything is switched on."""
    lines = ["Run: %s" % plan["run_name"],
             "  duration     %s hours" % plan["duration_hours"],
             "  temperature  %s C" % plan["temperature_c"]]
    for name, settings in recipe_module.chambers(plan):
        strain = settings.get("strain")
        if isinstance(strain, dict):
            how = "%s%% at %s cycles/min" % (strain.get("amplitude_pct"),
                                             strain.get("cycles_per_min"))
        else:
            how = "none (still chamber)"
        lines.append("  chamber %s    strain %s, flow %s uL/min"
                     % (name, how, settings.get("flow_ul_per_min", 0)))
    for name, settings in recipe_module.chambers(plan):
        dosing = settings.get("dosing")
        if isinstance(dosing, dict):
            how_much = ("%s mL" % dosing["ml"] if "ml" in dosing
                        else "%s s of pump" % dosing["pump_seconds"])
            lines.append("  chamber %s    dose %s at %s hours"
                         % (name, how_much,
                            ", ".join(str(h) for h in dosing["at_hours"])))
    imaging = plan.get("imaging") or {}
    if imaging.get("every_minutes"):
        lines.append("  imaging      every %s minutes" % imaging["every_minutes"])
    return "\n".join(lines)


def apply_setpoints(board, plan):
    """Send the recipe to the board once, at the start of the run."""
    board.send("SET TEMP %s" % plan["temperature_c"])
    for name, settings in recipe_module.chambers(plan):
        strain = settings.get("strain")
        if isinstance(strain, dict):
            board.send("SET %s STRAIN %s %s" % (name,
                                                strain.get("amplitude_pct", 0),
                                                strain.get("cycles_per_min", 0)))
        else:
            board.send("SET %s STRAIN 0 0" % name)
        board.send("SET %s FLOW %s" % (name, settings.get("flow_ul_per_min", 0)))


def open_log(path, plan, simulated):
    new = not os.path.exists(path)
    handle = open(path, "a", newline="", encoding="utf-8")
    writer = csv.writer(handle)
    if new:
        writer.writerow(["# Bodily run log"])
        writer.writerow(["# run_name", plan["run_name"]])
        writer.writerow(["# started", time.strftime("%Y-%m-%d %H:%M:%S")])
        writer.writerow(["# source", "SIMULATED, not measured data" if simulated
                         else "measured from hardware"])
        writer.writerow(["elapsed_s", "temp_c", "pd_a_counts", "pd_b_counts",
                         "pressure_kpa", "humidity_pct", "oxygen_pct",
                         "strain_phase_a", "strain_phase_b", "image_file",
                         "event"])
    return handle, writer


def main(argv=None):
    args = parse_args(argv)

    plan = recipe_module.load(args.recipe)
    problems = recipe_module.validate(plan)
    if problems:
        print("This recipe cannot be run:")
        for problem in problems:
            print("  - %s" % problem)
        return 1

    print(describe(plan))
    if args.dry_run:
        print("\nRecipe is valid. Nothing was switched on (--dry-run).")
        return 0

    sample_s = float(plan.get("sample_seconds", 60))

    if args.simulate:
        board = hardware.FakeBoard(time_scale=args.speed, seed=1,
                                   report_interval_s=sample_s)
        shutter = camera.FakeCamera()
        print("\nSIMULATED RUN - no hardware, invented sensor readings"
              + (" , %gx speed" % args.speed if args.speed != 1 else ""))
    elif args.port:
        board = hardware.SerialBoard(args.port)
        shutter = camera.RealCamera()
        print("\nConnected to board on %s" % args.port)
    else:
        print("Give either --simulate or --port. Nothing was switched on.")
        return 1

    run_dir = os.path.join(args.out, plan["run_name"])
    os.makedirs(run_dir, exist_ok=True)
    log_path = os.path.join(run_dir, "log.csv")
    handle, writer = open_log(log_path, plan, args.simulate)

    interval_s = float((plan.get("imaging") or {}).get("every_minutes", 0)) * 60.0
    duration_s = float(plan["duration_hours"]) * 3600.0
    next_image_at = 0.0
    next_sample_at = 0.0
    rows = 0

    # every dose the recipe asks for, as (seconds_from_start, chamber, milliseconds)
    doses = []
    for name, settings in recipe_module.chambers(plan):
        dosing = settings.get("dosing")
        if isinstance(dosing, dict):
            for hour in dosing["at_hours"]:
                doses.append([float(hour) * 3600.0, name,
                              recipe_module.dose_milliseconds(dosing)])
    doses.sort()

    print("Logging to %s" % log_path)
    print("Press Ctrl-C to stop early; the chamber is switched off cleanly.\n")

    try:
        apply_setpoints(board, plan)
        while True:
            line = board.read_line()
            if line is None:
                continue
            if not line.startswith("DATA,"):
                print("board: %s" % line)
                continue

            fields = line.split(",")[1:]
            elapsed_s = float(fields[0]) / 1000.0
            if elapsed_s >= duration_s:
                print("\nRun finished: %s hours elapsed." % plan["duration_hours"])
                break

            # the real board talks once a second; the recipe decides how often
            # that is actually worth writing down
            if elapsed_s < next_sample_at:
                continue
            next_sample_at = elapsed_s + sample_s

            events = []
            while doses and elapsed_s >= doses[0][0]:
                _, name, ms = doses.pop(0)
                board.send("DOSE %s %d" % (name, ms))
                events.append("dose_%s_%dms" % (name, ms))
                print("  dosed chamber %s for %.1f s at %.1f h"
                      % (name, ms / 1000.0, elapsed_s / 3600.0))

            image_name = ""
            if interval_s and elapsed_s >= next_image_at:
                image_name = shutter.capture(run_dir, elapsed_s)
                next_image_at = elapsed_s + interval_s
                print("  captured %s" % image_name)

            writer.writerow([round(elapsed_s, 1)] + fields[1:] + [image_name, " ".join(events)])
            handle.flush()
            rows += 1
            if rows % 10 == 0:
                print("  t=%6.0fs  %5.2f C  A=%s  B=%s  %s kPa"
                      % (elapsed_s, float(fields[1]), fields[2], fields[3], fields[4]))

    except KeyboardInterrupt:
        print("\nStopped by hand.")
    finally:
        board.close()
        handle.close()
        print("\n%d readings written to %s" % (rows, log_path))

    return 0


if __name__ == "__main__":
    sys.exit(main())
