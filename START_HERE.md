# Start here

You do not need any hardware, and you do not need to install anything beyond
Python itself. Everything below runs on a laptop with nothing plugged in.

These steps are written for a Mac. If you are on Windows, the only difference is
how you open the terminal and that you type `python` instead of `python3` — say
so and this file will get a Windows column.

## 1. Check you have Python

Open **Terminal** (press ⌘ and the space bar, type `terminal`, press return). A
window appears where you type commands and press return after each one.

Type this and press return:

```bash
python3 --version
```

If it prints something like `Python 3.11.6`, you are ready. If it says "command
not found", go to [python.org/downloads](https://www.python.org/downloads/),
download the macOS installer, run it, then close and reopen Terminal and try
again.

## 2. Go to the folder with the code

```bash
cd ~/Downloads/bodily-control/host
```

`cd` means "change directory". Adjust the path to wherever you put the folder.
If you are not sure of the path, type `cd ` (with a space) and then drag the
`host` folder from Finder into the Terminal window — it fills in the path for
you. Press return.

Type `ls` and press return. You should see `bodily_run.py` and the other files.

## 3. Check an experiment recipe without running it

```bash
python3 bodily_run.py ../recipes/strain_vs_still.yaml --dry-run
```

This reads the recipe, checks it is sensible and prints the experiment in
English. Nothing is switched on. Try breaking it: open
`recipes/strain_vs_still.yaml` in TextEdit, change `temperature_c` to `90`, save,
and run the command again. It should refuse and tell you why. Change it back.

## 4. Run a whole 48-hour experiment in under a minute

```bash
python3 bodily_run.py ../recipes/strain_vs_still.yaml --simulate --speed 3600
```

`--simulate` means there is no chamber: a stand-in Arduino invents the sensor
readings. `--speed 3600` runs one simulated hour per real second.

You will see the board acknowledge each setting, then images being captured and
readings scrolling past. At the end it tells you how many readings it wrote.
Look in `runs/strain_vs_still_01/` — there is `log.csv` and a folder of images.
Open `log.csv` in Numbers or Excel if you want to see it.

## 5. Draw the run

This one needs an extra piece of software, so install it first:

```bash
pip3 install matplotlib
python3 plot_run.py runs/strain_vs_still_01/log.csv
```

`pip3` is Python's installer; that first line downloads a plotting library. The
second line writes `run_plot.png` next to the log.

## 6. Check the strain measurement

```bash
python3 analyse_strain.py --selftest
```

This makes pictures of a membrane with two ink markers a known distance apart,
measures them with the same code that will measure real camera frames, and
reports how far off it was. Nothing is installed and no camera is involved.

## If something goes wrong

- **`command not found: python3`** — Python is not installed, see step 1.
- **`No such file or directory`** — you are not in the right folder. Type `pwd`
  to see where you are, and `ls` to see what is there.
- **`ModuleNotFoundError: No module named 'matplotlib'`** — only `plot_run.py`
  needs it. Run the `pip3 install matplotlib` line in step 5.
- **It is scrolling forever** — hold control and press C to stop it. The program
  switches everything off cleanly when you do that, which is deliberate.

## When you do have hardware

Your Arduino board is enough to try the firmware on its own, with no sensors
attached. Install the free Arduino IDE, open
`firmware/bodily_firmware/bodily_firmware.ino`, upload it to the board, then open
Tools → Serial Monitor at 9600 baud. You should see `READY` and then a `DATA,`
line every second. Type `SET TEMP 37` into the monitor and press return; it
should answer `ACK SET TEMP 37`. The readings will be nonsense because nothing is
wired up, but the board is running your control logic and talking to you.
