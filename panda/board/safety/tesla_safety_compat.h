// Helpers and angle-steering checks from 0.11.2 opendbc/safety (helpers.h, lateral.h),
// for the legacy Tesla safety modes on 0.9.7. The 0.9.7 angle checks for other cars are unchanged.
// The 0.11.2 angle command check is named tesla_steer_angle_cmd_checks here because 0.9.7 already
// has steer_angle_cmd_checks with a different limits type.
#pragma once

// Real-time angle message counters (0.11.2 opendbc/safety/safety.h).
uint32_t rt_angle_msgs = 0;
uint32_t ts_angle_check_last = 0;
extern safety_config current_safety_config;
bool steering_disengage = false;
bool steering_disengage_prev = false;  // defined in safety.h after the modes are included
#define KPH_TO_MS (1.0 / 3.6)
#define MS_TO_KPH 3.6

static const float ISO_LATERAL_ACCEL = 3.0;  // m/s^2
static const float EARTH_G = 9.81;
static const float AVERAGE_ROAD_ROLL = 0.06;  // ~3.4 degrees, 6% superelevation
#pragma once



// cppcheck-suppress-macro misra-c2012-1.2; allow __typeof__ extension
// cppcheck-suppress-macro misra-c2012-17.3; suppress false implicit declaration alert on typeof extension
#define SAFETY_MIN(a, b) ({ \
  __typeof__(a) _a = (a); \
  __typeof__(b) _b = (b); \
  (_a < _b) ? _a : _b; \
})

// cppcheck-suppress-macro misra-c2012-1.2; allow __typeof__ extension
// cppcheck-suppress-macro misra-c2012-17.3; suppress false implicit declaration alert on typeof extension
#define SAFETY_MAX(a, b) ({ \
  __typeof__(a) _a = (a); \
  __typeof__(b) _b = (b); \
  (_a > _b) ? _a : _b; \
})

// cppcheck-suppress-macro misra-c2012-1.2; allow __typeof__ extension
// cppcheck-suppress-macro misra-c2012-17.3; suppress false implicit declaration alert on typeof extension
#define SAFETY_CLAMP(x, low, high) ({ \
  __typeof__(x) __x = (x); \
  __typeof__(low) __low = (low);\
  __typeof__(high) __high = (high);\
  (__x > __high) ? __high : ((__x < __low) ? __low : __x); \
})

// cppcheck-suppress-macro misra-c2012-1.2; allow __typeof__ extension
// cppcheck-suppress-macro misra-c2012-17.3; suppress false implicit declaration alert on typeof extension
#define SAFETY_ABS(a) ({ \
  __typeof__(a) _a = (a); \
  (_a > 0) ? _a : (-_a); \
})

#define SAFETY_UNUSED(x) ((void)(x))

// Update an MSB-first CRC8 with one byte; callers choose the initial value and final XOR.
static inline uint8_t crc8_update(uint8_t initial_crc, uint8_t data, uint8_t poly) {
  uint8_t crc = initial_crc ^ data;
  for (int i = 0; i < 8; i++) {
    if ((crc & 0x80U) != 0U) {
      crc = (crc << 1) ^ poly;
    } else {
      crc <<= 1;
    }
  }
  return crc;
}

// Compare address and bus as one key: CANPacket_t has a 29-bit address and 3-bit bus.
static bool msg_matches_addr_bus(const CANPacket_t *msg, uint32_t addr, uint32_t bus) {
  uint32_t actual = ((uint32_t)msg->addr << 3) | (uint32_t)msg->bus;
  uint32_t expected = (addr << 3) | bus;
  return actual == expected;
}

// Compare address, bus, and decoded byte length as one key.
static bool msg_matches_addr_bus_len(const CANPacket_t *msg, uint32_t addr, uint32_t bus, uint32_t len) {
  uint64_t actual = ((uint64_t)msg->addr << 10) | ((uint64_t)msg->bus << 7) | (uint64_t)dlc_to_len[msg->data_len_code];
  uint64_t expected = ((uint64_t)addr << 10) | ((uint64_t)bus << 7) | (uint64_t)len;
  return actual == expected;
}

#define MSG_MATCHES_SELECT(_msg, _addr, _bus, _len, NAME, ...) NAME
#define msg_matches(...) MSG_MATCHES_SELECT(__VA_ARGS__, msg_matches_addr_bus_len, msg_matches_addr_bus)(__VA_ARGS__)

// compute the time elapsed (in microseconds) from 2 counter samples
// case where ts < ts_last is ok: overflow is properly re-casted into uint32_t
static inline uint32_t safety_get_ts_elapsed(uint32_t ts, uint32_t ts_last) {
  return ts - ts_last;
}

static bool safety_max_limit_check(int val, const int MAX_VAL, const int MIN_VAL) {
  return (val > MAX_VAL) || (val < MIN_VAL);
}

// interp function that holds extreme values
static float safety_interpolate(struct lookup_t xy, float x) {
  int size = sizeof(xy.x) / sizeof(xy.x[0]);
  float ret = xy.y[size - 1];  // default output is last point

  // x is lower than the first point in the x array. Return the first point
  if (x <= xy.x[0]) {
    ret = xy.y[0];

  } else {
    // find the index such that (xy.x[i] <= x < xy.x[i+1]) and linearly interp
    for (int i=0; i < (size - 1); i++) {
      if (x < xy.x[i+1]) {
        float x0 = xy.x[i];
        float y0 = xy.y[i];
        float dx = xy.x[i+1] - x0;
        float dy = xy.y[i+1] - y0;
        // dx should not be zero as xy.x is supposed to be monotonic
        dx = SAFETY_MAX(dx, 0.0001);
        ret = (dy * (x - x0) / dx) + y0;
        break;
      }
    }
  }
  return ret;
}

// 0.11.2 opendbc/safety types used by the legacy Tesla modes.
typedef struct {
  const int max_angle;
  const float angle_deg_to_can;
  const struct lookup_t angle_rate_up_lookup;
  const struct lookup_t angle_rate_down_lookup;
  const uint32_t frequency;              // Hz
} AngleSteeringLimits;

typedef struct {
  const float slip_factor;
  const float steer_ratio;
  const float wheelbase;
} AngleSteeringParams;

#ifndef MAX_RT_INTERVAL
#define MAX_RT_INTERVAL 250000U
#endif
static bool rt_angle_rate_limit_check(AngleSteeringLimits limits) {
  bool violation = false;
  uint32_t ts = microsecond_timer_get();

  // *** angle real time rate limit check ***
  int max_rt_msgs = ((float)limits.frequency * MAX_RT_INTERVAL / 1e6 * 1.2) + 1;  // 1.2x buffer
  if ((int)rt_angle_msgs > max_rt_msgs) {
    violation = true;
  }

  rt_angle_msgs += 1U;

  // every RT_INTERVAL reset message counter
  uint32_t ts_elapsed = safety_get_ts_elapsed(ts, ts_angle_check_last);
  if (ts_elapsed >= MAX_RT_INTERVAL) {
    rt_angle_msgs = 0;
    ts_angle_check_last = ts;
  }

  return violation;
}

static bool steer_angle_cmd_inactive_check(int desired_angle, int max_angle) {
  const int max_inactive_angle = SAFETY_CLAMP(angle_meas.max, -max_angle, max_angle) + 1;
  const int min_inactive_angle = SAFETY_CLAMP(angle_meas.min, -max_angle, max_angle) - 1;
  return safety_max_limit_check(desired_angle, max_inactive_angle, min_inactive_angle);
}

// Safety checks for angle-based steering commands
bool steer_angle_cmd_checks_with_lateral_permission(int desired_angle, bool steer_control_enabled, const AngleSteeringLimits limits, bool lateral_allowed) {
  bool violation = false;

  if (lateral_allowed && steer_control_enabled) {
    // convert floating point angle rate limits to integers in the scale of the desired angle on CAN,
    // add 1 to not false trigger the violation. also fudge the speed by 1 m/s so rate limits are
    // always slightly above openpilot's in case we read an updated speed in between angle commands
    // TODO: this speed fudge can be much lower, look at data to determine the lowest reasonable offset
    const float fudged_speed = (vehicle_speed.min / VEHICLE_SPEED_FACTOR) - 1.;
    int delta_angle_up = (safety_interpolate(limits.angle_rate_up_lookup, fudged_speed) * limits.angle_deg_to_can) + 1.;
    int delta_angle_down = (safety_interpolate(limits.angle_rate_down_lookup, fudged_speed) * limits.angle_deg_to_can) + 1.;

    // allow down limits at zero since small floats from openpilot will be rounded to 0
    // TODO: openpilot should be cognizant of this and not send small floats
    int highest_desired_angle = desired_angle_last + ((desired_angle_last > 0) ? delta_angle_up : delta_angle_down);
    int lowest_desired_angle = desired_angle_last - ((desired_angle_last >= 0) ? delta_angle_down : delta_angle_up);

    // check for violation;
    violation |= safety_max_limit_check(desired_angle, highest_desired_angle, lowest_desired_angle);
  }
  desired_angle_last = desired_angle;

  // Angle should be close to current angle while not steering
  if (!steer_control_enabled) {
    violation |= steer_angle_cmd_inactive_check(desired_angle, limits.max_angle);
  }

  // No angle control allowed when controls are not allowed
  if (!lateral_allowed) {
    violation |= steer_control_enabled;
  }

  // reset to current angle if either controls is not allowed or there's a violation
  if (violation || !lateral_allowed) {
    desired_angle_last = SAFETY_CLAMP(angle_meas.values[0], -limits.max_angle, limits.max_angle);
  }

  return violation;
}

// All existing callers retain exactly the original controls_allowed permission.
bool tesla_steer_angle_cmd_checks(int desired_angle, bool steer_control_enabled, const AngleSteeringLimits limits) {
  return steer_angle_cmd_checks_with_lateral_permission(desired_angle, steer_control_enabled, limits, controls_allowed);
}

// Safety checks for curvature-based steering commands

static float get_curvature_factor(const float speed, const AngleSteeringParams params) {
  // Matches VehicleModel.curvature_factor()
  return 1. / (1. - (params.slip_factor * (speed * speed))) / params.wheelbase;
}

static float get_angle_from_curvature(const float curvature, const float curvature_factor, const AngleSteeringParams params) {
  // Matches VehicleModel.get_steer_from_curvature()
  static const float RAD_TO_DEG = 57.29577951308232;
  return curvature * params.steer_ratio / curvature_factor * RAD_TO_DEG;
}

bool steer_angle_cmd_checks_vm(int desired_angle, bool steer_control_enabled, const AngleSteeringLimits limits,
                               const AngleSteeringParams params) {
  // This check uses a simple vehicle model to allow for constant lateral acceleration and jerk limits across all speeds.
  // TODO: remove the inaccurate breakpoint angle limiting function above and always use this one

  // Highway curves are rolled in the direction of the turn, add tolerance to compensate
  static const float MAX_LATERAL_ACCEL = ISO_LATERAL_ACCEL + (EARTH_G * AVERAGE_ROAD_ROLL);  // ~3.6 m/s^2
  // Lower than ISO 11270 lateral jerk limit, which is 5.0 m/s^3
  static const float MAX_LATERAL_JERK = 3.0 + (EARTH_G * AVERAGE_ROAD_ROLL);  // ~3.6 m/s^3

  const float fudged_speed = SAFETY_MAX((vehicle_speed.min / VEHICLE_SPEED_FACTOR) - 1.0, 1.0);
  const float curvature_factor = get_curvature_factor(fudged_speed, params);

  bool violation = false;

  if (controls_allowed && steer_control_enabled) {
    // *** ISO lateral jerk limit ***
    // calculate maximum angle rate per second
    const float max_curvature_rate_sec = MAX_LATERAL_JERK / (fudged_speed * fudged_speed);
    const float max_angle_rate_sec = get_angle_from_curvature(max_curvature_rate_sec, curvature_factor, params);

    // finally get max angle delta per frame
    const float max_angle_delta = max_angle_rate_sec / (float)limits.frequency;
    const int max_angle_delta_can = (max_angle_delta * limits.angle_deg_to_can) + 1.;

    // NOTE: symmetric up and down limits
    const int highest_desired_angle = desired_angle_last + max_angle_delta_can;
    const int lowest_desired_angle = desired_angle_last - max_angle_delta_can;

    violation |= safety_max_limit_check(desired_angle, highest_desired_angle, lowest_desired_angle);

    // *** ISO lateral accel limit ***
    const float max_curvature = MAX_LATERAL_ACCEL / (fudged_speed * fudged_speed);
    const float max_angle = get_angle_from_curvature(max_curvature, curvature_factor, params);
    const int max_angle_can = (max_angle * limits.angle_deg_to_can) + 1.;

    violation |= safety_max_limit_check(desired_angle, max_angle_can, -max_angle_can);

    // *** angle real time rate limit check ***
    violation |= rt_angle_rate_limit_check(limits);
  }
  desired_angle_last = desired_angle;

  // Angle should either be 0 or same as current angle while not steering
  if (!steer_control_enabled) {
    violation |= steer_angle_cmd_inactive_check(desired_angle, limits.max_angle);
  }

  // No angle control allowed when controls are not allowed
  if (!controls_allowed) {
    violation |= steer_control_enabled;
  }

  // reset to current angle if either controls is not allowed or there's a violation
  if (violation || !controls_allowed) {
    desired_angle_last = SAFETY_CLAMP(angle_meas.values[0], -limits.max_angle, limits.max_angle);
  }

  return violation;
}

// BogPilot legacy Tesla (AP1 / Pre-AP) lateral stage 1: ISO lateral-accel bound and absolute angle cap for angle commands
// whose rate is limited by lookup tables (steer_angle_cmd_checks_with_lateral_permission). The accel part is the one in
// steer_angle_cmd_checks_vm: same constants, same fudged speed (1 m/s below the slowest recent speed, floored at 1 m/s).
// Tightening only. On a violation the rate-limit reference is put back on the measured wheel, as the vm check does.
bool steer_angle_lat_accel_check(int desired_angle, bool steer_control_enabled, bool lateral_allowed, const AngleSteeringLimits limits,
                                 const AngleSteeringParams params) {
  static const float MAX_LATERAL_ACCEL = ISO_LATERAL_ACCEL + (EARTH_G * AVERAGE_ROAD_ROLL);  // ~3.6 m/s^2

  const float fudged_speed = SAFETY_MAX((vehicle_speed.min / VEHICLE_SPEED_FACTOR) - 1.0, 1.0);
  const float curvature_factor = get_curvature_factor(fudged_speed, params);

  bool violation = false;
  if (lateral_allowed && steer_control_enabled) {
    const float max_curvature = MAX_LATERAL_ACCEL / (fudged_speed * fudged_speed);
    const float max_angle = get_angle_from_curvature(max_curvature, curvature_factor, params);
    const int max_angle_can = (max_angle * limits.angle_deg_to_can) + 1.;
    violation |= safety_max_limit_check(desired_angle, max_angle_can, -max_angle_can);
    violation |= safety_max_limit_check(desired_angle, limits.max_angle, -limits.max_angle);
  }

  if (violation) {
    desired_angle_last = SAFETY_CLAMP(angle_meas.values[0], -limits.max_angle, limits.max_angle);
  }
  return violation;
}

// BogPilot legacy Tesla (AP1 / Pre-AP) lateral stage 2: lateral-jerk bound on the change of an ANGLE command from the last one,
// and the real-time message count, for the modes whose rate is otherwise limited only by the lookup tables. Same jerk constant,
// vehicle model and fudged speed as steer_angle_cmd_checks_vm, symmetric up and down, per command frame at limits.frequency.
// Tightening only. Reads desired_angle_last and does not move it: call it before the table check (which moves it), and on a
// violation put the reference back on the measured wheel with steer_angle_reset_to_meas().
bool steer_angle_jerk_check(int desired_angle, bool steer_control_enabled, bool lateral_allowed, const AngleSteeringLimits limits,
                            const AngleSteeringParams params) {
  static const float MAX_LATERAL_JERK = 3.0 + (EARTH_G * AVERAGE_ROAD_ROLL);  // ~3.6 m/s^3

  bool violation = false;
  if (lateral_allowed && steer_control_enabled) {
    const float fudged_speed = SAFETY_MAX((vehicle_speed.min / VEHICLE_SPEED_FACTOR) - 1.0, 1.0);
    const float curvature_factor = get_curvature_factor(fudged_speed, params);
    const float max_curvature_rate_sec = MAX_LATERAL_JERK / (fudged_speed * fudged_speed);
    const float max_angle_rate_sec = get_angle_from_curvature(max_curvature_rate_sec, curvature_factor, params);
    const float max_angle_delta = max_angle_rate_sec / (float)limits.frequency;
    const int max_angle_delta_can = (max_angle_delta * limits.angle_deg_to_can) + 1.;
    violation |= safety_max_limit_check(desired_angle, desired_angle_last + max_angle_delta_can, desired_angle_last - max_angle_delta_can);
    violation |= rt_angle_rate_limit_check(limits);
  }
  return violation;
}

void steer_angle_reset_to_meas(const AngleSteeringLimits limits) {
  desired_angle_last = SAFETY_CLAMP(angle_meas.values[0], -limits.max_angle, limits.max_angle);
}

// 0.11.2 opendbc/safety/safety.h: disable controls if speeds from two sources are too far apart.
static void speed_mismatch_check(const float speed_2) {
  const float MAX_SPEED_DELTA = 2.0;  // m/s
  bool is_invalid_speed = SAFETY_ABS(speed_2 - ((float)vehicle_speed.values[0] / VEHICLE_SPEED_FACTOR)) > MAX_SPEED_DELTA;
  if (is_invalid_speed) {
    controls_allowed = false;
  }
}

void can_set_checksum(CANPacket_t *packet);
void can_send(CANPacket_t *to_push, uint8_t bus_number, bool skip_tx_hook);
