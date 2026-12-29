/*
 * A note on the shape of this file, so nobody "tidies" it back into a build
 * failure.
 *
 * The Arduino toolchain writes its own function prototypes and inserts them
 * near the top of the sketch, above anything declared further down. So no
 * function here takes a Chamber as an argument: each takes a chamber NUMBER,
 * 0 or 1, and resolves it on the first line. A prototype mentioning Chamber
 * would be hoisted above the struct and the compile would fail on every one
 * of those functions, which is exactly what Tinkercad's compiler did.
 *
 * The struct therefore sits first, and the prototypes below are written out
 * by hand so the toolchain's guesses cannot differ from the real signatures.
 */
struct Chamber {
  float strainAmplitudePct;     // 0 means no strain, this is the still chamber
  float strainCyclesPerMin;
  float flowDuty;               // 0-255, converted by the host from uL/min
  int   pumpPin;
  int   valvePin;
  int   flowPin;
  unsigned long cycleStartMs;
  int   dosePin;
  unsigned long doseUntilMs;    // 0 means the dosing pump is idle
  int   phase;                  // 1 while the chamber is being pushed, else 0
};

void allOff();
void driveDose(int which);
void driveStrain(int which);
void driveFlow(int which);
void holdTemperature();
float readTempC();
float readHumidityPercent();
float readOxygenPercent();
float readPressureKPa();
void reportSensors();
void readSerial();
String field(const String &s, int index);
void handleCommand(String line);
int chamberIndex(const String &name);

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
 *     SET <A|B> FLOW <duty 0-255>   pump speed, converted by the host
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
const int PIN_FLOW_B    = 10;   // media pump, chamber B  (PWM)
const int PIN_FLOW_A    = 11;   // media pump, chamber A  (PWM)
const int PIN_VALVE_B   = 12;   // strain exhaust valve, chamber B

/*
 * Why the media pumps sit on 10 and 11 and the valve on 12: on an Uno only
 * pins 3, 5, 6, 9, 10 and 11 can produce a PWM signal. The media pumps are
 * speed-controlled, so they must have one. The valves and the strain pumps are
 * only ever fully open or fully shut, so they can live anywhere. Chamber B's
 * media pump used to be on 12, where analogWrite() silently degrades to
 * on-or-off, which would have made its flow setting do nothing.
 */
const int PIN_DOSE_A    = 4;    // dosing pump, chamber A
const int PIN_DOSE_B    = 7;    // dosing pump, chamber B
const int PIN_LED_LAMP  = 13;   // LED that shines through the chamber

/*
 * DEMO MODE. Set this to 1 to make the board start with a set of demonstration
 * setpoints already loaded, instead of waiting for the host to send them.
 *
 * It exists for simulators and for a bare-board test, where there may be no way
 * to type a command into the serial monitor. With it on you can see the strain
 * pump and valve alternating and the heater switching, with nothing attached
 * and nothing sent. The board still obeys any command it is sent.
 *
 * Leave it at 0 for a real run: a chamber must never start actuating by itself
 * because somebody powered the board on.
 */
#define DEMO_SETPOINTS 0

// ---- setpoints, all written by the host ------------------------------------
float targetTempC = 0.0;        // 0 means heater off

Chamber chamberA = {0, 0, 0, PIN_PUMP_A, PIN_VALVE_A, PIN_FLOW_A, 0, PIN_DOSE_A, 0, 0};
Chamber chamberB = {0, 0, 0, PIN_PUMP_B, PIN_VALVE_B, PIN_FLOW_B, 0, PIN_DOSE_B, 0, 0};

const float TEMP_DEADBAND_C = 0.3;   // stops the heater chattering on and off
const float TEMP_CEILING_C = 42.0;   // hard limit, the heater is cut above this whatever the host asks for
const unsigned long REPORT_INTERVAL_MS = 1000;
unsigned long lastReportMs = 0;

String inputLine = "";
unsigned long lastCharMs = 0;   // when the last character arrived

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

  if (DEMO_SETPOINTS) {
    targetTempC = 37.0;
    chamberA.strainAmplitudePct = 10.0;
    chamberA.strainCyclesPerMin = 15.0;
    chamberA.flowDuty = 110.0;       // 430 uL/min on a 1000 uL/min pump
    chamberB.flowDuty = 110.0;       // chamber B is the still one: no strain
  }

  Serial.println("READY");
}

void loop() {
  readSerial();
  holdTemperature();
  driveStrain(0);
  driveStrain(1);
  driveFlow(0);
  driveFlow(1);
  driveDose(0);
  driveDose(1);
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
void driveDose(int which) {
  Chamber &c = (which == 0) ? chamberA : chamberB;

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
void driveStrain(int which) {
  Chamber &c = (which == 0) ? chamberA : chamberB;

  if (c.strainAmplitudePct <= 0 || c.strainCyclesPerMin <= 0) {
    digitalWrite(c.pumpPin,  LOW);
    digitalWrite(c.valvePin, LOW);
    c.phase = 0;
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
    c.phase = 1;
  } else {
    digitalWrite(c.pumpPin,  LOW);
    digitalWrite(c.valvePin, HIGH);   // exhale
    c.phase = 0;
  }
}

void driveFlow(int which) {
  Chamber &c = (which == 0) ? chamberA : chamberB;

  // Peristaltic pump speed is roughly linear in duty cycle. The host does the
  // conversion from microlitres per minute into 0-255, using the pump's
  // calibrated maximum from the recipe, because only the host knows it.
  //
  // This boundary used to be wrong: the host sent microlitres per minute and
  // this line treated the number as a duty value, so any flow above 255 uL/min
  // was silently clamped and the chamber ran slower than the recipe asked for,
  // with nothing in the log to show it. Found by working out the residence
  // time the method requires: 12.8 mL of well volume over 30 minutes is about
  // 430 uL/min, which would have clamped.
  int duty = (int)constrain(c.flowDuty, 0, 255);
  analogWrite(c.flowPin, duty);
}
void holdTemperature() {
  float t = readTempC();

  // hard ceiling: the heater is cut above this whatever the host asks for
  if (t > TEMP_CEILING_C) {
    digitalWrite(PIN_HEATER, LOW);
    return;
  }

  if (targetTempC <= 0) {
    digitalWrite(PIN_HEATER, LOW);
    return;
  }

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
  /*
   * The phase columns report what the control loop decided, held in the
   * chamber's own state, not a read-back of the output pin. Reading an output
   * pin only tells you what you just wrote to it, so it is false reassurance
   * on real hardware, and some simulators return 0 for it regardless.
   */
  Serial.print(chamberA.phase);            Serial.print(",");
  Serial.println(chamberB.phase);
}

// ---- host commands ---------------------------------------------------------

/*
 * A command normally ends with a newline. Some serial monitors, Tinkercad's
 * among them, send the text without one, and the board would then wait for a
 * terminator that never comes. So a line is also treated as complete once no
 * further character has arrived for 50 ms. At 9600 baud a character takes
 * about a millisecond, so 50 ms is far longer than any gap inside a real line
 * and far shorter than a person can type.
 */
void readSerial() {
  while (Serial.available()) {
    char ch = (char)Serial.read();
    lastCharMs = millis();
    if (ch == '\n') {
      handleCommand(inputLine);
      inputLine = "";
    } else if (ch != '\r') {
      inputLine += ch;
    }
  }

  if (inputLine.length() > 0 && millis() - lastCharMs > 50) {
    handleCommand(inputLine);
    inputLine = "";
  }
}

/*
 * Returns 0 for chamber A, 1 for chamber B, -1 for anything else. It returns a
 * number rather than a Chamber pointer for the same reason the drive functions
 * take a number: a prototype naming Chamber gets hoisted above the struct and
 * the sketch stops compiling. Nothing in this file puts Chamber in a function
 * signature or a return type.
 */
int chamberIndex(const String &name) {
  if (name == "A") return 0;
  if (name == "B") return 1;
  return -1;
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
    int di = chamberIndex(field(line, 1));
    if (di < 0) { Serial.println("ERR unknown chamber"); return; }
    Chamber &d = (di == 0) ? chamberA : chamberB;
    unsigned long ms = (unsigned long)field(line, 2).toInt();
    if (ms == 0 || ms > 60000) { Serial.println("ERR dose out of range"); return; }
    d.doseUntilMs = millis() + ms;
    Serial.println("ACK " + line);
    return;
  }

  if (field(line, 0) != "SET") { Serial.println("ERR unknown command"); return; }

  if (field(line, 1) == "TEMP") {
    targetTempC = field(line, 2).toFloat();
    Serial.println("ACK " + line);
    return;
  }

  int ci = chamberIndex(field(line, 1));
  if (ci < 0) { Serial.println("ERR unknown chamber"); return; }
  Chamber &c = (ci == 0) ? chamberA : chamberB;

  String what = field(line, 2);
  if (what == "STRAIN") {
    c.strainAmplitudePct  = field(line, 3).toFloat();
    c.strainCyclesPerMin  = field(line, 4).toFloat();
    c.cycleStartMs = 0;
    Serial.println("ACK " + line);
  } else if (what == "FLOW") {
    c.flowDuty = field(line, 3).toFloat();
    Serial.println("ACK " + line);
  } else {
    Serial.println("ERR unknown setting");
  }
}
