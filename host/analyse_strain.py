#!/usr/bin/env python3
"""
Measuring the strain that was actually delivered.

    python3 analyse_strain.py relaxed.pgm stretched.pgm --commanded 10

Prints the distance between the two ink markers in each frame, the strain that
implies, and how far that is from the strain the recipe asked for. The gap
between commanded and delivered is the number the instrument exists to report:
a dial nobody checks is a setting, a dial that is checked is a measurement.

    python3 analyse_strain.py --selftest

runs the measurement against pictures with a known answer, across the whole
range of strains the chamber will be asked for, and reports the worst error. It
needs no camera and nothing installed.
"""

import argparse
import sys

import markers


def measure(relaxed_path, stretched_path):
    relaxed = markers.load(relaxed_path)
    stretched = markers.load(stretched_path)
    d0 = markers.marker_separation(relaxed)
    d1 = markers.marker_separation(stretched)
    return d0, d1, markers.strain_percent(d0, d1)


def selftest(verbose=True):
    """Check the measurement against pictures whose true strain we set."""
    import make_test_frames

    worst = 0.0
    rows = []
    for truth in (0.0, 2.0, 5.0, 10.0, 15.0, 20.0, 25.0):
        relaxed = markers.Grey(
            make_test_frames.WIDTH, make_test_frames.HEIGHT,
            make_test_frames.draw_frame(make_test_frames.BASE_SEPARATION, seed=1))
        stretched = markers.Grey(
            make_test_frames.WIDTH, make_test_frames.HEIGHT,
            make_test_frames.draw_frame(
                make_test_frames.BASE_SEPARATION * (1.0 + truth / 100.0), seed=2))

        measured = markers.strain_percent(
            markers.marker_separation(relaxed),
            markers.marker_separation(stretched))
        error = abs(measured - truth)
        worst = max(worst, error)
        rows.append((truth, measured, error))

    if verbose:
        print("  true strain   measured   error")
        for truth, measured, error in rows:
            print("    %6.2f%%     %6.2f%%   %5.3f points" % (truth, measured, error))
        print("\n  Worst error across the range: %.3f percentage points." % worst)
        print("  The proposal's target is 1 percentage point.")
        print("  %s" % ("PASS" if worst <= 1.0 else "FAIL - the measurement is not good enough"))
    return worst


def main(argv=None):
    parser = argparse.ArgumentParser(description="Measure delivered strain from two frames.")
    parser.add_argument("relaxed", nargs="?", help="image of the membrane relaxed")
    parser.add_argument("stretched", nargs="?", help="image of the membrane stretched")
    parser.add_argument("--commanded", type=float,
                        help="the strain the recipe asked for, in percent")
    parser.add_argument("--selftest", action="store_true",
                        help="check the measurement against pictures with a known answer")
    args = parser.parse_args(argv)

    if args.selftest:
        print("Marker measurement self-test, no camera, no hardware:\n")
        return 0 if selftest() <= 1.0 else 1

    if not (args.relaxed and args.stretched):
        parser.print_help()
        return 1

    d0, d1, delivered = measure(args.relaxed, args.stretched)
    print("relaxed    markers %.2f px apart" % d0)
    print("stretched  markers %.2f px apart" % d1)
    print("delivered strain   %.2f%%" % delivered)
    if args.commanded is not None:
        gap = delivered - args.commanded
        print("commanded strain   %.2f%%" % args.commanded)
        print("difference         %+.2f percentage points" % gap)
    return 0


if __name__ == "__main__":
    sys.exit(main())
