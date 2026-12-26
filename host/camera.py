"""
Taking the pictures.

Two classes with the same single method, capture():

    RealCamera   grabs a frame from a USB camera (needs opencv-python)
    FakeCamera   writes a small placeholder image instead, so the imaging
                 schedule can be tested with no camera attached

The camera is not decoration. Delivered strain is measured from two ink markers
painted on the membrane: the distance between them in a relaxed frame and in a
stretched frame gives the real strain amplitude, which is compared against the
amplitude the recipe asked for. That comparison is what turns strain from a
setting into a measurement, and it is the heart of the novelty claim.

Marker tracking itself is the next piece to write, in analyse_strain.py.
"""

import os


def _frame_name(run_dir, elapsed_s):
    return os.path.join(run_dir, "images", "t%07ds.png" % int(elapsed_s))


class RealCamera:
    def __init__(self, index=0):
        try:
            import cv2
        except ImportError:
            raise RuntimeError(
                "opencv-python is not installed. Run 'pip install opencv-python', "
                "or use --simulate."
            )
        self.cv2 = cv2
        self.capture_device = cv2.VideoCapture(index)
        if not self.capture_device.isOpened():
            raise RuntimeError("no camera found at index %d" % index)

    def capture(self, run_dir, elapsed_s):
        ok, frame = self.capture_device.read()
        if not ok:
            return "CAMERA_FAILED"
        path = _frame_name(run_dir, elapsed_s)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.cv2.imwrite(path, frame)
        return os.path.basename(path)


class FakeCamera:
    """Writes a tiny valid PNG so the rest of the program has a real file to
    point at, without needing any image library installed."""

    # a 1x1 grey PNG, written byte for byte
    PLACEHOLDER = bytes([
        0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A,
        0x00, 0x00, 0x00, 0x0D, 0x49, 0x48, 0x44, 0x52,
        0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01,
        0x08, 0x02, 0x00, 0x00, 0x00, 0x90, 0x77, 0x53,
        0xDE, 0x00, 0x00, 0x00, 0x0C, 0x49, 0x44, 0x41,
        0x54, 0x08, 0xD7, 0x63, 0x60, 0x60, 0x60, 0x00,
        0x00, 0x00, 0x04, 0x00, 0x01, 0x27, 0x34, 0x27,
        0x0A, 0x00, 0x00, 0x00, 0x00, 0x49, 0x45, 0x4E,
        0x44, 0xAE, 0x42, 0x60, 0x82,
    ])

    def capture(self, run_dir, elapsed_s):
        path = _frame_name(run_dir, elapsed_s)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(self.PLACEHOLDER)
        return os.path.basename(path)
