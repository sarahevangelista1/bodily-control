#!/usr/bin/env python3
"""
Making test pictures of the membrane, with no camera.

Draws a lit membrane with two ink markers on it, at a separation we choose.
Because we choose it, we know the right answer, so the measurement code can be
checked against it:

    python3 make_test_frames.py --strain 10 --out test_frames
    python3 analyse_strain.py test_frames/relaxed.pgm test_frames/stretched.pgm --commanded 10

The pictures are deliberately unkind: uneven lighting across the frame and
speckle noise, because a real membrane under an LED is never evenly lit.
"""

import argparse
import math
import os
import random

WIDTH, HEIGHT = 320, 240
BASE_SEPARATION = 120.0      # pixels between the markers with the membrane flat
MARKER_RADIUS = 6.0


def draw_frame(separation, seed=0, noise=6, vignette=55):
    """Return a flat list of pixel values: a lit membrane with two ink dots."""
    rng = random.Random(seed)
    cx, cy = WIDTH / 2.0, HEIGHT / 2.0
    left = (cx - separation / 2.0, cy)
    right = (cx + separation / 2.0, cy)

    pixels = []
    for y in range(HEIGHT):
        for x in range(WIDTH):
            # uneven lighting: brightest in the middle, falling off at the edges
            falloff = math.hypot(x - cx, y - cy) / math.hypot(cx, cy)
            value = 210 - vignette * falloff
            value += rng.gauss(0, noise)

            for mx, my in (left, right):
                distance = math.hypot(x - mx, y - my)
                if distance <= MARKER_RADIUS:
                    value = 25 + rng.gauss(0, noise / 2.0)
                elif distance <= MARKER_RADIUS + 1.5:
                    # a soft edge, as a real out-of-focus ink dot has
                    edge = (distance - MARKER_RADIUS) / 1.5
                    value = 25 + edge * (value - 25)

            pixels.append(max(0, min(255, int(round(value)))))
    return pixels


def write_pgm(path, pixels):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(b"P5\n%d %d\n255\n" % (WIDTH, HEIGHT))
        handle.write(bytes(pixels))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strain", type=float, default=10.0,
                        help="percent the markers move apart in the stretched frame")
    parser.add_argument("--out", default="test_frames")
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()

    relaxed = BASE_SEPARATION
    stretched = BASE_SEPARATION * (1.0 + args.strain / 100.0)

    write_pgm(os.path.join(args.out, "relaxed.pgm"), draw_frame(relaxed, args.seed))
    write_pgm(os.path.join(args.out, "stretched.pgm"), draw_frame(stretched, args.seed + 1))

    print("Wrote %s/relaxed.pgm and %s/stretched.pgm" % (args.out, args.out))
    print("Markers %.1f px apart relaxed, %.1f px apart stretched, a true strain of %.2f%%"
          % (relaxed, stretched, args.strain))


if __name__ == "__main__":
    main()
