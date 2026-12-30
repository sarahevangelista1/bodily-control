# Breathing Biofilms — control software

Breathing Biofilms AKA - Bodily (Previous name) is a two-chamber benchtop platform for growing bacterial biofilms under
body-like conditions, built so that **mechanical strain becomes a dial you can
turn on a living biofilm** while the biofilm is read without being destroyed.
Two matched chambers run side by side: one breathes, one sits still, everything
else identical.

This repository is the software that runs it. Anyone can clone it, run it
against a simulated chamber with no hardware at all, and see exactly what the
instrument does.

## What is here

```
firmware/bodily_firmware/   Arduino sketch: holds temperature, pulses the
                            strain pump and valve, reports sensors once a second
host/bodily_run.py          the program a scientist runs: reads a recipe,
                            drives the chamber, captures images, writes the log
host/recipe.py              reads and checks the run recipe
host/hardware.py            the real board, and a fake board that invents
                            plausible readings so the software runs with nothing
host/camera.py              the imaging schedule
host/plot_run.py            draws a finished run
host/markers.py             finds the two ink markers in an image
host/analyse_strain.py      commanded strain versus delivered strain
host/make_test_frames.py    makes membrane pictures with a known answer
recipes/                    example experiments
```

New to this? Read [START_HERE.md](START_HERE.md) instead, which assumes nothing
is installed and no hardware exists.

## Try it with no hardware

Nothing to install. Python 3 only.

```bash
cd host
python3 bodily_run.py ../recipes/strain_vs_still.yaml --dry-run
python3 bodily_run.py ../recipes/strain_vs_still.yaml --simulate --speed 3600
python3 plot_run.py runs/strain_vs_still_01/log.csv      # needs matplotlib
```

`--speed 3600` runs one simulated hour per real second, so a 48-hour experiment
finishes in under a minute. The sensor readings in this mode are invented by
`hardware.FakeBoard`: the log file and the plot are both stamped **SIMULATED**
so that simulated output can never be mistaken for measured data.

## The run recipe

A recipe is the only file a scientist edits. It is plain text:

```yaml
run_name: strain_vs_still_01
duration_hours: 48
temperature_c: 37
sample_seconds: 60

chamber_A:
  strain: {amplitude_pct: 10, cycles_per_min: 15}
  flow_ul_per_min: 50

chamber_B:
  strain: none
  flow_ul_per_min: 50

imaging:
  every_minutes: 30
```

The recipe is checked before anything is switched on, so a typo stops the run in
the first second rather than ruining a two-day experiment.

## How the work is split

The **Arduino** does only the fast, dumb, safety-critical work: pulse the valve
and pump so the membrane bulges, hold 37 °C, read the sensors, report once a
second. It never decides anything.

The **host computer** (a laptop, or a Raspberry Pi) runs the experiment: it
reads the recipe, sends the setpoints, triggers the camera on schedule, measures
the delivered strain from the images, and writes the CSV log. Imaging and image
analysis cannot run on an Uno, so that half lives off-board.

They talk over USB in plain text, one command per line, which means you can open
a serial monitor and drive the chamber by hand while debugging:

```
SET TEMP 37
SET A STRAIN 10 15
SET A FLOW 50
STOP
```

## Strain is measured, not just commanded

The pneumatic drive sets the strain the recipe asks for. Two ink markers painted
on the membrane are tracked in the camera images, and the distance between them
in a relaxed frame and a stretched frame gives the strain that was actually
delivered. Commanded and delivered are logged together. That comparison is what
makes strain a measurement rather than a setting.

```bash
cd host
python3 analyse_strain.py --selftest
```

That checks the measurement against pictures of a membrane whose true marker
separation was set by the program that drew them, across 0 to 25% strain. It
currently recovers the true strain to within **0.2 percentage points**, against
a target of 1.

**What that number does and does not show.** It tests the measurement code:
thresholding, grouping the dark pixels, finding each marker's centre to a
fraction of a pixel, and converting a distance into a strain. It is run against
drawn images with uneven lighting and noise, not photographs. It says nothing
about focus, lens distortion, or the fact that a bulging membrane moves towards
the camera as well as outwards, which makes the markers look further apart than
they are. Those are optical problems to be measured on the real rig and
corrected for, and they are likely to dominate the error budget. The honest
claim is that the software half of the measurement is done and verified.

## Running it in Tinkercad, with no board

The firmware is written so it can be run in **Tinkercad Circuits**, a free
in-browser Arduino simulator. Tinkercad's parts library has no ADS1115 ADC and
no DS18B20 probe, so in simulation those are stood in for:

| real hardware | simulation stand-in |
| --- | --- |
| DS18B20 temperature probe | TMP36 analog sensor on A0 |
| photodiode via ADS1115 (16-bit) | potentiometer on A1 / A2 (10-bit) |
| pressure sensor | potentiometer on A3 |
| pump, valve, heater | LEDs on the same pins |

The control logic, the serial protocol and the timing are identical. Only the
sensor front end differs, and on the real build the two photodiode reads become
I²C reads from the ADS1115.

## Status

The hardware does not exist yet. The software is being written and tested first,
against simulated sensors, so that the instrument's behaviour is defined and
demonstrable before the first part is bought.

## Licence

MIT. Use it, change it, build one.
