"""
Talking to the chamber board - for real, or pretending.

Two classes with exactly the same methods:

    SerialBoard  speaks to a real Arduino over USB
    FakeBoard    invents plausible sensor readings, so the whole program can be
                 developed, run and demonstrated with no hardware at all

Everything above this file is written against that shared interface and cannot
tell the difference. That is what lets the control program be finished and
tested before a single part has been bought.
"""

import math
import random
import time


class BoardError(Exception):
    pass


# ---------------------------------------------------------------------------


class SerialBoard:
    """A real Arduino on a USB port. Needs: pip install pyserial"""

    def __init__(self, port, baud=9600):
        try:
            import serial  # imported here so the fake board needs no library
        except ImportError:
            raise BoardError(
                "pyserial is not installed. Run 'pip install pyserial', "
                "or use --simulate to run without hardware."
            )
        self.link = serial.Serial(port, baud, timeout=2)
        time.sleep(2)          # the Uno resets when the port opens
        self.link.reset_input_buffer()

    def send(self, command):
        self.link.write((command + "\n").encode("ascii"))

    def read_line(self):
        line = self.link.readline().decode("ascii", errors="replace").strip()
        return line or None

    def close(self):
        try:
            self.send("STOP")
        finally:
            self.link.close()


# ---------------------------------------------------------------------------


class FakeBoard:
    """A stand-in Arduino.

    It accepts the same commands and emits the same DATA lines, with readings
    that behave the way the real chamber should:

      - temperature climbs towards the setpoint and then holds, with noise
      - the photodiode signal falls as the biofilm thickens, because a thicker
        layer scatters and absorbs more of the LED light
      - line pressure rises and falls with the strain cycle, and sits flat in
        the chamber with strain switched off

    None of these numbers are data. They exist so that every line of the
    control program can be run and seen working. Anything produced in this mode
    is labelled 'simulated' in the log file.
    """

    def __init__(self, time_scale=1.0, seed=None, report_interval_s=1.0):
        self.time_scale = time_scale      # 60 makes one real second = one minute
        self.report_interval_s = report_interval_s
        self.strain_optical_factor = 1.0
        self.random = random.Random(seed)
        self.start = time.time()
        self.target_temp = 0.0
        self.temp = 21.0                  # starts at room temperature
        self.chambers = {
            "A": {"amplitude_pct": 0.0, "cycles_per_min": 0.0, "flow": 0.0},
            "B": {"amplitude_pct": 0.0, "cycles_per_min": 0.0, "flow": 0.0},
        }
        self._pending = ["READY"]
        self._last_report = 0.0

    # -- the same two methods the real board has ----------------------------

    def send(self, command):
        parts = command.split()
        if not parts:
            return
        if parts[0] == "PING":
            self._pending.append("PONG")
        elif parts[0] == "STOP":
            for settings in self.chambers.values():
                settings.update(amplitude_pct=0.0, cycles_per_min=0.0, flow=0.0)
            self.target_temp = 0.0
            self._pending.append("ACK STOP")
        elif parts[0] == "DOSE":
            self._pending.append("ACK " + command)
        elif parts[0] == "SET" and parts[1] == "TEMP":
            self.target_temp = float(parts[2])
            self._pending.append("ACK " + command)
        elif parts[0] == "SET" and parts[1] in self.chambers:
            settings = self.chambers[parts[1]]
            if parts[2] == "STRAIN":
                settings["amplitude_pct"] = float(parts[3])
                settings["cycles_per_min"] = float(parts[4])
            elif parts[2] == "FLOW":
                settings["flow"] = float(parts[3])
            self._pending.append("ACK " + command)
        else:
            self._pending.append("ERR unknown command")

    def read_line(self):
        if self._pending:
            return self._pending.pop(0)

        now = self.elapsed_seconds()
        if now - self._last_report < self.report_interval_s:
            time.sleep(min(0.05, self.report_interval_s / max(self.time_scale, 1.0)))
            return None
        self._last_report = now
        return self._data_line(now)

    def close(self):
        self.send("STOP")

    # -- how long the simulated experiment thinks it has been running -------

    def elapsed_seconds(self):
        return (time.time() - self.start) * self.time_scale

    # -- the invented physics -----------------------------------------------

    def _data_line(self, now):
        self._step_temperature(now)
        pd_a = self._photodiode("A", now)
        pd_b = self._photodiode("B", now)
        pressure = self._pressure(now)
        phase_a = self._phase("A", now)
        phase_b = self._phase("B", now)
        humidity = 92.0 + self.random.gauss(0, 0.8)     # a sealed, warm, wet box
        oxygen = 20.9 + self.random.gauss(0, 0.2)       # logged, never controlled
        return "DATA,%d,%.2f,%d,%d,%.1f,%.1f,%.1f,%d,%d" % (
            int(now * 1000), self.temp, pd_a, pd_b, pressure,
            humidity, oxygen, phase_a, phase_b
        )

    def _step_temperature(self, now):
        """A first-order approach to the setpoint, like a real heated block.

        The step is worked out from how much *simulated* time has passed, not
        from how many times this function was called. Doing it the other way
        made the temperature diverge to nonsense the moment the run was sped
        up, which is exactly the kind of bug the simulator is here to catch.
        """
        dt = max(0.0, now - getattr(self, "_last_temp_time", now))
        self._last_temp_time = now
        settle_tau_s = 300.0                     # reaches 37 C in roughly 20 min
        goal = self.target_temp if self.target_temp > 0 else 21.0
        approach = 1.0 - math.exp(-dt / settle_tau_s)
        self.temp += (goal - self.temp) * approach
        self.temp += self.random.gauss(0, 0.05)

    def _photodiode(self, chamber, now):
        """Counts out of 32767, as the ADS1115 would report them.

        A clean chamber transmits nearly all the light. As the biofilm grows the
        signal falls on an S-shaped curve: a lag phase, then fast growth, then a
        plateau. Strain is given a small effect here purely so the two chambers
        do not look identical while developing; the real effect is the unknown
        the instrument exists to measure.
        """
        hours = now / 3600.0
        clean = 30000.0
        lag, steepness = 8.0, 0.30
        growth = 1.0 / (1.0 + math.exp(-steepness * (hours - lag)))
        # The strained chamber is given NO built-in difference: the factor is
        # 1.0 on purpose. What strain does to a biofilm is the unknown this
        # instrument exists to measure, so inventing a difference here would
        # put a made-up answer into every plot the software draws. Raise
        # strain_optical_factor only while debugging, never for a figure.
        strained = self.chambers[chamber]["amplitude_pct"] > 0
        depth = 0.55 * (self.strain_optical_factor if strained else 1.0)
        signal = clean * (1.0 - depth * growth)
        return max(0, int(signal + self.random.gauss(0, 60)))

    def _pressure(self, now):
        amp = self.chambers["A"]["amplitude_pct"]
        rate = self.chambers["A"]["cycles_per_min"]
        if amp <= 0 or rate <= 0:
            return 101.3 + self.random.gauss(0, 0.05)
        phase = 2 * math.pi * (now / (60.0 / rate))
        return 101.3 + amp * 0.12 * max(0.0, math.sin(phase)) + self.random.gauss(0, 0.05)

    def _phase(self, chamber, now):
        settings = self.chambers[chamber]
        if settings["amplitude_pct"] <= 0 or settings["cycles_per_min"] <= 0:
            return 0
        period = 60.0 / settings["cycles_per_min"]
        push = min(0.45, settings["amplitude_pct"] / 100.0 * 2.0)
        return 1 if (now % period) < period * push else 0
