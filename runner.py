import time
from threading import Lock
import mysql.connector
from gpiozero import Button

# ------------------------------
# GPIO PIN ASSIGNMENTS
# ------------------------------
FUEL_IN_PIN = 17 
FUEL_OUT_PIN = 27
SPEED_IR_PIN = 6
RPM_IR_PIN = 5
GEAR_UP_PIN = 23
GEAR_DOWN_PIN = 24

# ------------------------------
# CONSTANTS
# ------------------------------
FUEL_IN_LITERS_PER_PULSE = 0.00265957
FUEL_OUT_LITERS_PER_PULSE = 0.000182

WHEEL_CIRCUMFERENCE = 0.19
SPEED_PULSES_PER_REV = 12
RPM_PULSES_PER_REV = 1
DEBOUNCE_TIME = 0.002

TANK_CAPACITY_L = 35.0

# ------------------------------
# GLOBAL VARIABLES
# ------------------------------
fuel_in_pulses = 0
fuel_out_pulses = 0
speed_pulses = 0
rpm_pulses = 0
gear = 0

current_fuel_available = 0.0  # preserved
petrol_empty_alerted = False  # warning flag

fuel_in_burst_pulses = 0
fuel_in_burst_active = False

fuel_out_burst_pulses = 0
fuel_out_burst_active = False
previous_rpm = 0

lock = Lock()
last_times = {"fuel_in": 0, "fuel_out": 0, "rpm1": 0, "rpm": 0}

# ------------------------------
# MYSQL CONNECTION
# ------------------------------
conn = mysql.connector.connect(
    host="localhost",
    user="sensor",
    password="strongpassword",
    database="trainer2",
    port=3306
)
cursor = conn.cursor()

# ------------------------------
# EVENT HANDLERS
# ------------------------------
def pulse_handler(name):
    global fuel_in_pulses, fuel_out_pulses, speed_pulses, rpm_pulses
    now = time.time()
    if now - last_times[name] > DEBOUNCE_TIME:
        with lock:
            if name == "fuel_in":
                fuel_in_pulses += 1
            elif name == "fuel_out":
                fuel_out_pulses += 1
            elif name == "rpm1":
                speed_pulses += 1
            elif name == "rpm":
                rpm_pulses += 1
        last_times[name] = now

def gear_up_pressed():
    global gear
    with lock:
        gear = min(gear + 1, 6)

def gear_down_pressed():
    global gear
    with lock:
        gear = max(gear - 1, 0)

# ------------------------------
# GPIO BUTTONS
# ------------------------------
fuel_in = Button(FUEL_IN_PIN, pull_up=False)
fuel_out = Button(FUEL_OUT_PIN, pull_up=False)
speed_sensor1 = Button(SPEED_IR_PIN, pull_up=False)
rpm_sensor = Button(RPM_IR_PIN, pull_up=False)
gear_up = Button(GEAR_UP_PIN, pull_up=True, bounce_time=0.3)
gear_down = Button(GEAR_DOWN_PIN, pull_up=True, bounce_time=0.3)

fuel_in.when_pressed = lambda: pulse_handler("fuel_in")
fuel_out.when_pressed = lambda: pulse_handler("fuel_out")
speed_sensor1.when_pressed = lambda: pulse_handler("rpm1")
rpm_sensor.when_pressed = lambda: pulse_handler("rpm")
gear_up.when_pressed = gear_up_pressed
gear_down.when_pressed = gear_down_pressed

# ------------------------------
# MAIN LOOP
# ------------------------------
def collect_data(interval=1.0):
    global fuel_in_pulses, fuel_out_pulses, speed_pulses, rpm_pulses
    global fuel_in_burst_pulses, fuel_in_burst_active
    global fuel_out_burst_pulses, fuel_out_burst_active
    global previous_rpm, current_fuel_available, petrol_empty_alerted

    print("Starting sensor monitoring...")
    time.sleep(2)

    while True:
        time.sleep(interval)

        with lock:
            f_in = fuel_in_pulses
            f_out = fuel_out_pulses
            s_pulses = speed_pulses
            r_pulses = rpm_pulses
            g = gear

            fuel_in_pulses = fuel_out_pulses = speed_pulses = rpm_pulses = 0

        # ---- SPEED & RPM ----
        speed_kmph = ((s_pulses / SPEED_PULSES_PER_REV) * WHEEL_CIRCUMFERENCE) * 100
        rpm_value = (r_pulses / RPM_PULSES_PER_REV) * 60

        db_flowin_l = 0.0
        db_flowout_l = 0.0
        db_current_fuel = None  # Only store at burst

        # ------------------------------
        # FUEL IN BURST
        # ------------------------------
        if f_in > 0:
            fuel_in_burst_active = True
            fuel_in_burst_pulses += f_in

        elif fuel_in_burst_active:
            fuel_in_l = fuel_in_burst_pulses * FUEL_IN_LITERS_PER_PULSE
            db_flowin_l = fuel_in_l

            # ---- ADD TO TANK ----
            current_fuel_available = min(current_fuel_available + fuel_in_l, TANK_CAPACITY_L)
            petrol_empty_alerted = False
            db_current_fuel = current_fuel_available  # Store only at burst

            print(f"\n⛽ Fuel IN Burst: {fuel_in_l*1000:.2f} ml | Tank: {current_fuel_available:.2f} L")

            fuel_in_burst_pulses = 0
            fuel_in_burst_active = False

        # ------------------------------
        # FUEL OUT BURST (RPM DEPENDENT)
        # ------------------------------
        if rpm_value > 0:
            if previous_rpm == 0:
                fuel_out_burst_active = True
                fuel_out_burst_pulses = 0
            fuel_out_burst_pulses += f_out

        if previous_rpm > 0 and rpm_value == 0 and fuel_out_burst_active:
            fuel_out_l = fuel_out_burst_pulses * FUEL_OUT_LITERS_PER_PULSE
            db_flowout_l = fuel_out_l

            # ---- SUBTRACT FROM TANK ----
            current_fuel_available = max(current_fuel_available - fuel_out_l, 0.0)
            db_current_fuel = current_fuel_available  # Store only at burst

            if current_fuel_available == 0.0 and not petrol_empty_alerted:
                print("\n❌ PETROL EMPTY — REFUEL REQUIRED")
                petrol_empty_alerted = True

            print(f"\n🔥 Fuel OUT Burst: {fuel_out_l*1000:.2f} ml | Tank: {current_fuel_available:.2f} L")

            fuel_out_burst_pulses = 0
            fuel_out_burst_active = False

        previous_rpm = rpm_value

        # ------------------------------
        # DATABASE INSERT
        # ------------------------------
        try:
            cursor.execute(
                """
                INSERT INTO sen12
                (timestamp, flowin, flowout, speed, rpm, gear, predicted_mileage, current_available)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    time.strftime("%Y-%m-%d %H:%M:%S"),
                    db_flowin_l,
                    db_flowout_l,
                    speed_kmph,
                    int(rpm_value),
                    g,
                    16.0,
                    db_current_fuel  # Will be None if no burst
                )
            )
            conn.commit()
        except mysql.connector.Error as e:
            print(f"MySQL insert error: {e}")

        # ---- LIVE OUTPUT (EXCEPT current fuel) ----
        live_fuel_out_ml = fuel_out_burst_pulses * FUEL_OUT_LITERS_PER_PULSE * 1000
        print(
            f"RPM:{int(rpm_value):4d} | "
            f"Speed:{speed_kmph:5.2f} | "
            f"Gear:{g} | "
            f"Fuel OUT live:{live_fuel_out_ml:6.2f} ml",
            end="\r",
            flush=True
        )

# ------------------------------
# ENTRY POINT
# ------------------------------
if __name__ == "__main__":
    try:
        collect_data()
    except KeyboardInterrupt:
        cursor.close()
        conn.close()
