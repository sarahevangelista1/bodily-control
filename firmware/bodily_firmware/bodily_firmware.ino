/*
 * Bodily - chamber firmware
 * -------------------------
 * Runs on an Arduino Uno (or compatible). This board does only the fast,
 * dumb, safety-critical work:
 *
 *   - pulses the pneumatic valve + pump so the membrane bulges (cyclic strain)
 *   - switches the heater to hold the set temperature
 *   - reads the sensors and reports them once a second
 *
 * It never decides anything about the experiment. The host computer reads the
 * run recipe and sends setpoints over USB; the board just holds them.
 *
 * ---------------------------------------------------------------------------
 * SIMULATION NOTE (read this before judging the wiring)
 *
 * This sketch is written so it can be run in Tinkercad Circuits with no
 * hardware at all. Tinkercad's part library does not contain the ADS1115
 * 16-bit ADC or the DS18B20 temperature probe, so in simulation:
 *
 *   real hardware                  simulation stand-in
 *   ---------------------------    ----------------------------------
 *   DS18B20 on a 1-Wire pin        TMP36 analog sensor on A0
 *   photodiode via ADS1115         potentiometer on A1 (chamber A)
 *   photodiode via ADS1115         potentiometer on A2 (chamber B)
 *   pressure sensor                potentiometer on A3
 *   pump / valve / heater          LEDs on their output pins
 *
 * The control logic, the serial protocol and the timing are identical in both
 * cases. Only the sensor front end differs: on real hardware the two
 * analogRead() calls for the photodiodes are replaced by ADS1115 reads over
 * I2C, which gives 16-bit resolution instead of the Uno's 10-bit.
 * ---------------------------------------------------------------------------
 *
 * SERIAL PROTOCOL (9600 baud, one command per line)
 *   Host -> board
 *     SET TEMP <celsius>
 *     SET <A|B> STRAIN <amplitude_percent> <cycles_per_min>
 *     SET <A|B> FLOW <microlitres_per_min>
 *     DOSE <A|B> <milliseconds> run the dosing pump for that long
 *     STOP                      all actuators off
 *     PING                      board replies PONG
 *   Board -> host
 *     READY                     sent once on boot
 *     DATA,<ms>,<temp_c>,<pd_a>,<pd_b>,<pressure_kpa>,<humidity_pct>,
 *          <oxygen_pct>,<phase_a>,<phase_b>
 *     ACK <echo of command>
 *     ERR <reason>
 */

// ---- pin map ---------------------------------------------------------------
const int PIN_TEMP      = A0;   // TMP36 in simulation, DS18B20 on real build
const int PIN_PD_A      = A1;   // photodiode, chamber A
const int PIN_PD_B      = A2;   // photodiode, chamber B
const int PIN_PRESSURE  = A3;   // pneumatic line pressure
const int PIN_HUMIDITY  = A4;   // see the note below
const int PIN_OXYGEN    = A5;   // see the note below

/*
 * Humidity and oxygen are LOGGED, never controlled. They are recorded so that
 * a run can be reported honestly: "the chamber sat at this humidity and this
 * oxygen level while the experiment ran".
 *
 * Pin note, stated plainly because it differs between simulation and the real
 * build. An Uno has six analog pins, and two of them (A4, A5) are also the I2C
 * bus. In Tinkercad these two are potentiometers standing in for the sensors.
 * On the real build the photodiodes move off A1/A2 onto the ADS1115, humidity
 * comes from a BME280 sharing the I2C bus, and the oxygen sensor takes one of
 * the freed analog pins. The reported DATA line is identical either way.
 */

const int PIN_HEATER    = 3;    // MOSFET or relay
const int PIN_PUMP_A    = 5;    // strain pump, chamber A
const int PIN_VALVE_A   = 6;    // strain exhaust valve, chamber A
const int PIN_PUMP_B    = 9;    // strain pump, chamber B
const int PIN_VALVE_B   = 10;   // strain exhaust valve, chamber B
const int PIN_FLOW_A    = 11;   // media pump, chamber A
const int PIN_FLOW_B    = 12;   // media pump, chamber B
const int PIN_DOSE_A    = 4;    // dosing pump, chamber A
const int PIN_DOSE_B    = 7;    // dosing pump, chamber B
const int PIN_LED_LAMP  = 13;   // LED that shines through the chamber

// ---- setpoints, all written by the host ------------------------------------
float targetTempC = 0.0;        // 0 means heater off

struct Chamber {
  float strainAmplitudePct;     // 0 means no strain, this is the still chamber
  float strainCyclesPerMin;
  float flowUlPerMin;
  int   pumpPin;
  int   valvePin;
  int   flowPin;
  unsigned long cycleStartMs;
  int   dosePin;
  unsigned long doseUntilMs;    // 0 means the dosing pump is idle
};

Chamber chamberA = {0, 0, 0, PIN_PUMP_A, PIN_VALVE_A, PIN_FLOW_A, 0, PIN_DOSE_A, 0};
Chamber chamberB = {0, 0, 0, PIN_PUMP_B, PIN_VALVE_B, PIN_FLOW_B, 0, PIN_DOSE_B, 0};

const float TEMP_DEADBAND_C = 0.3;   // stops the heater chattering on and off
const unsigned long REPORT_INTERVAL_MS = 1000;
unsigned long lastReportMs = 0;

String inputLine = "";

void setup() {
  Serial.begin(9600);

  pinMode(PIN_HEATER,   OUTPUT);
  pinMode(PIN_PUMP_A,   OUTPUT);
  pinMode(PIN_VALVE_A,  OUTPUT);
  pinMode(PIN_PUMP_B,   OUTPUT);
  pinMode(PIN_VALVE_B,  OUTPUT);
  pinMode(PIN_FLOW_A,   OUTPUT);
  pinMode(PIN_FLOW_B,   OUTPUT);
  pinMode(PIN_DOSE_A,   OUTPUT);
  pinMode(PIN_DOSE_B,   OUTPUT);
  pinMode(PIN_LED_LAMP, OUTPUT);

  allOff();
  inputLine.reserve(64);

  Serial.println("READY");
}

void loop() {
  readSerial();
  holdTemperature();
  driveStrain(chamberA);
  driveStrain(chamberB);
  driveFlow(chamberA);
  driveFlow(chamberB);
  driveDose(chamberA);
  driveDose(chamberB);
  reportSensors();
}

// ---- actuators -------------------------------------------------------------

void allOff() {
  digitalWrite(PIN_HEATER,  LOW);
  digitalWrite(PIN_PUMP_A,  LOW);
  digitalWrite(PIN_VALVE_A, LOW);
  digitalWrite(PIN_PUMP_B,  LOW);
  digitalWrite(PIN_VALVE_B, LOW);
  analogWrite(PIN_FLOW_A,   0);
  analogWrite(PIN_FLOW_B,   0);
  digitalWrite(PIN_DOSE_A,  LOW);
  digitalWrite(PIN_DOSE_B,  LOW);
  digitalWrite(PIN_LED_LAMP, LOW);
}

/*
 * Scheduled dosing.
 *
 * A third small pump per chamber adds a drug, or swaps in fresh medium, at a
 * time the recipe sets. The host sends DOSE <chamber> <milliseconds> and the
 * board runs that pump for exactly that long. Volume comes from the pump's
 * calibrated rate, so the host converts millilitres into milliseconds before
 * sending.
 *
 * It is written without delay() on purpose: the chamber must keep breathing
 * and keep holding temperature while it doses.
 */
void driveDose(Chamber &c) {
  if (c.doseUntilMs == 0) return;
  if (millis() >= c.doseUntilMs) {
    digitalWrite(c.dosePin, LOW);
    c.doseUntilMs = 0;
  } else {
    digitalWrite(c.dosePin, HIGH);
  }
}

/*
 * Cyclic strain, the headline capability.
 *
 * One breath is split in two: the pump pressurises the sealed air space under
 * the flexible membrane so it bulges (inhale), then the pump stops and the
 * valve opens so it relaxes (exhale). Nothing crosses the sterile boundary and
 * there is no sliding seal, which is the failure mode that kills most
 * home-built stretching rigs.
 *
 * Amplitude is set by how long the pump runs inside each cycle: a larger
 * amplitude means a longer push. The *commanded* amplitude is what this
 * function delivers; the *delivered* amplitude is measured separately by the
 * host, from two ink markers tracked in the camera images. Those two numbers
 * are compared, which is what makes strain a measurement and not just a dial.
 */
void driveStrain(Chamber &c) {
  if (c.strainAmplitudePct <= 0 || c.strainCyclesPerMin <= 0) {
    digitalWrite(c.pumpPin,  LOW);
    digitalWrite(c.valvePin, LOW);
    return;
  }

  unsigned long periodMs = (unsigned long)(60000.0 / c.strainCyclesPerMin);
  unsigned long now = millis();
  if (c.cycleStartMs == 0 || now - c.cycleStartMs >= periodMs) {
    c.cycleStartMs = now;
  }
  unsigned long intoCycle = now - c.cycleStartMs;

  // fraction of the cycle spent pushing, scaled by amplitude, capped at 45%
  float pushFraction = min(0.45, c.strainAmplitudePct / 100.0 * 2.0);
  unsigned long pushMs = (unsigned long)(periodMs * pushFraction);

  if (intoCycle < pushMs) {
    digitalWrite(c.valvePin, LOW);    // hold the air in
    digitalWrite(c.pumpPin,  HIGH);   // inhale
  } else {
    digitalWrite(c.pumpPin,  LOW);
    digitalWrite(c.valvePin, HIGH);   // exhale
  }
}

void driveFlow(Chamber &c) {
  // crude but adequate: peristaltic pump speed is roughly linear in duty cycle.
  // The host converts a calibrated microlitres/min into 0-255 before sending.
  int duty = (int)constrain(c.flowUlPerMin, 0, 255);
  analogWrite(c.flowPin, duty);
}

void holdTemperature() {
  if (targetTempC <= 0) {
    digitalWrite(PIN_HEATER, LOW);
    return;
  }
  float t = readTempC();
  if (t < targetTempC - TEMP_DEADBAND_C) {
    digitalWrite(PIN_HEATER, HIGH);
  } else if (t > targetTempC + TEMP_DEADBAND_C) {
    digitalWrite(PIN_HEATER, LOW);
  }
}

// ---- sensors ---------------------------------------------------------------

float readTempC() {
  // TMP36: 10 mV per degree C, 500 mV offset at 0 C.
  // On the real build this becomes a DS18B20 1-Wire read.
  int raw = analogRead(PIN_TEMP);
  float volts = raw * 5.0 / 1024.0;
  return (volts - 0.5) * 100.0;
}

float readHumidityPercent() {
  // BME280 over I2C on the real build; a potentiometer in simulation
  return analogRead(PIN_HUMIDITY) * 100.0 / 1024.0;
}

float readOxygenPercent() {
  // galvanic oxygen cell on the real build; a potentiometer in simulation
  return analogRead(PIN_OXYGEN) * 25.0 / 1024.0;
}

float readPressureKPa() {
  // placeholder scaling until the real sensor is calibrated
  return analogRead(PIN_PRESSURE) * 100.0 / 1024.0;
}

void reportSensors() {
  unsigned long now = millis();
  if (now - lastReportMs < REPORT_INTERVAL_MS) return;
  lastReportMs = now;

  // The measurement lamp is switched on only for the reading itself. Over 48
  // hours that is a few seconds of light instead of two days of it, which
  // avoids slowly heating and bleaching the biofilm being measured. The
  // photodiode cannot tell the difference; the sample can.
  digitalWrite(PIN_LED_LAMP, HIGH);
  delay(20);                       // let the LED and the photodiode settle
  int pdA = analogRead(PIN_PD_A);
  int pdB = analogRead(PIN_PD_B);
  digitalWrite(PIN_LED_LAMP, LOW);

  Serial.print("DATA,");
  Serial.print(now);                       Serial.print(",");
  Serial.print(readTempC(), 2);            Serial.print(",");
  Serial.print(pdA);                       Serial.print(",");
  Serial.print(pdB);                       Serial.print(",");
  Serial.print(readPressureKPa(), 1);      Serial.print(",");
  Serial.print(readHumidityPercent(), 1);  Serial.print(",");
  Serial.print(readOxygenPercent(), 1);    Serial.print(",");
  Serial.print(digitalRead(PIN_PUMP_A));   Serial.print(",");
  Serial.println(digitalRead(PIN_PUMP_B));
}

// ---- host commands ---------------------------------------------------------

void readSerial() {
  while (Serial.available()) {
    char ch = (char)Serial.read();
    if (ch == '\n') {
      handleCommand(inputLine);
      inputLine = "";
    } else if (ch != '\r') {
      inputLine += ch;
    }
  }
}

Chamber* chamberByName(const String &name) {
  if (name == "A") return &chamberA;
  if (name == "B") return &chamberB;
  return NULL;
}

String field(const String &s, int index) {
  int start = 0, count = 0;
  for (int i = 0; i <= (int)s.length(); i++) {
    if (i == (int)s.length() || s[i] == ' ') {
      if (count == index) return s.substring(start, i);
      count++;
      start = i + 1;
    }
  }
  return "";
}

void handleCommand(String line) {
  line.trim();
  if (line.length() == 0) return;

  if (line == "PING") { Serial.println("PONG"); return; }
  if (line == "STOP") { allOff(); Serial.println("ACK STOP"); return; }

  if (field(line, 0) == "DOSE") {
    Chamber *d = chamberByName(field(line, 1));
    if (d == NULL) { Serial.println("ERR unknown chamber"); return; }
    unsigned long ms = (unsigned long)field(line, 2).toInt();
    if (ms == 0 || ms > 60000) { Serial.println("ERR dose out of range"); return; }
    d->doseUntilMs = millis() + ms;
    Serial.println("ACK " + line);
    return;
  }

  if (field(line, 0) != "SET") { Serial.println("ERR unknown command"); return; }

  if (field(line, 1) == "TEMP") {
    targetTempC = field(line, 2).toFloat();
    Serial.println("ACK " + line);
    return;
  }

  Chamber *c = chamberByName(field(line, 1));
  if (c == NULL) { Serial.println("ERR unknown chamber"); return; }

  String what = field(line, 2);
  if (what == "STRAIN") {
    c->strainAmplitudePct  = field(line, 3).toFloat();
    c->strainCyclesPerMin  = field(line, 4).toFloat();
    c->cycleStartMs = 0;
    Serial.println("ACK " + line);
  } else if (what == "FLOW") {
    c->flowUlPerMin = field(line, 3).toFloat();
    Serial.println("ACK " + line);
  } else {
    Serial.println("ERR unknown setting");
  }
}
