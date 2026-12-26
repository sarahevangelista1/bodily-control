"""
Finding the two ink markers in a picture of the membrane.

This is the piece that turns strain from a setting into a measurement. Two ink
dots are painted on the flexible membrane. When the membrane bulges they move
apart. The distance between them in a relaxed frame and in a stretched frame
gives the strain that was actually delivered, which is then compared against the
strain the recipe asked for.

It is written in plain Python with nothing installed, and it reads PGM images,
which are about the simplest image format there is. That means the whole
measurement can be tested with no camera and no libraries. For real camera
frames, convert_with_opencv() turns a JPEG or PNG into the same grey grid, and
that is the only part that needs opencv-python.
"""


class Grey:
    """A greyscale image: width, height, and one brightness value per pixel."""

    def __init__(self, width, height, pixels):
        self.width = width
        self.height = height
        self.pixels = pixels          # flat list, 0 = black, 255 = white

    def at(self, x, y):
        return self.pixels[y * self.width + x]


# --- getting an image in ----------------------------------------------------


def load_pgm(path):
    """Read a binary PGM (P5). No library needed."""
    with open(path, "rb") as handle:
        data = handle.read()

    fields = []
    index = 0
    while len(fields) < 4:
        while index < len(data) and data[index:index + 1].isspace():
            index += 1
        if data[index:index + 1] == b"#":                 # a comment line
            while index < len(data) and data[index] != 0x0A:
                index += 1
            continue
        start = index
        while index < len(data) and not data[index:index + 1].isspace():
            index += 1
        fields.append(data[start:index])
    index += 1                                            # one whitespace byte

    if fields[0] != b"P5":
        raise ValueError("%s is not a binary PGM (P5) file" % path)
    width, height, maxval = int(fields[1]), int(fields[2]), int(fields[3])
    if maxval > 255:
        raise ValueError("16-bit PGM files are not supported")

    pixels = list(data[index:index + width * height])
    if len(pixels) != width * height:
        raise ValueError("%s is truncated" % path)
    return Grey(width, height, pixels)


def convert_with_opencv(path):
    """Read any ordinary image file as grey. Needs opencv-python."""
    import cv2
    image = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise ValueError("could not read %s" % path)
    height, width = image.shape
    return Grey(width, height, image.reshape(-1).tolist())


def load(path):
    if path.lower().endswith(".pgm"):
        return load_pgm(path)
    return convert_with_opencv(path)


# --- finding the dots -------------------------------------------------------


def find_blobs(image, threshold=100, min_pixels=12):
    """Find dark patches, and return their centres, biggest first.

    The ink marks are much darker than the lit membrane, so everything darker
    than the threshold is treated as ink. Touching dark pixels are grouped
    together with a flood fill, and each group's centre of mass is its position.
    Centres come out fractional, which matters: a tenth of a pixel of movement
    is a real part of the measurement.
    """
    width, height = image.width, image.height
    seen = bytearray(width * height)
    blobs = []

    for start in range(width * height):
        if seen[start] or image.pixels[start] > threshold:
            continue

        stack = [start]
        seen[start] = 1
        members = []
        while stack:
            here = stack.pop()
            members.append(here)
            x, y = here % width, here // width
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, ny = x + dx, y + dy
                if 0 <= nx < width and 0 <= ny < height:
                    neighbour = ny * width + nx
                    if not seen[neighbour] and image.pixels[neighbour] <= threshold:
                        seen[neighbour] = 1
                        stack.append(neighbour)

        if len(members) >= min_pixels:
            sum_x = sum(m % width for m in members)
            sum_y = sum(m // width for m in members)
            blobs.append({
                "x": sum_x / float(len(members)),
                "y": sum_y / float(len(members)),
                "pixels": len(members),
            })

    blobs.sort(key=lambda b: -b["pixels"])
    return blobs


def marker_separation(image, threshold=100, min_pixels=12):
    """Distance in pixels between the two ink markers."""
    blobs = find_blobs(image, threshold, min_pixels)
    if len(blobs) < 2:
        raise ValueError("found %d marker(s), expected 2 - check the lighting "
                         "and the threshold" % len(blobs))
    a, b = blobs[0], blobs[1]
    dx = a["x"] - b["x"]
    dy = a["y"] - b["y"]
    return (dx * dx + dy * dy) ** 0.5


def strain_percent(relaxed_separation, stretched_separation):
    """How much further apart the markers are, as a percentage.

    This is engineering strain, the same definition the recipe uses when it
    asks for an amplitude, so the commanded and delivered numbers can be
    compared directly.
    """
    if relaxed_separation <= 0:
        raise ValueError("relaxed separation must be positive")
    return (stretched_separation - relaxed_separation) / relaxed_separation * 100.0
