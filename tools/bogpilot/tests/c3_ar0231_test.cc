// Host test for the AR0231 sensor class: prints the constructed sensor as key=value lines for
// test_c3_ar0231_sensor.py, or runs one probe of the slave address / exposure functions.
//   c3_ar0231_test dump | slave <port> | exposure <time> <gain_idx> <dc 0/1> | score <ev> <t> <g_idx> <gain> <gain_idx>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iterator>

#include "system/camerad/sensors/ar0231.h"

template <typename T>
static void dump_vec(const char *name, const std::vector<T> &v) {
  std::printf("%s=", name);
  for (size_t i = 0; i < v.size(); i++) std::printf("%s%u", i ? "," : "", (unsigned)v[i]);
  std::printf("\n");
}

static void dump_regs(const char *name, const std::vector<i2c_random_wr_payload> &v) {
  std::printf("%s=", name);
  for (size_t i = 0; i < v.size(); i++) std::printf("%s%x:%x", i ? "," : "", v[i].reg_addr, v[i].reg_data);
  std::printf("\n");
}

int main(int argc, char **argv) {
  AR0231 s;
  const char *mode = argc > 1 ? argv[1] : "dump";
  if (!std::strcmp(mode, "slave")) {
    std::printf("%d\n", s.getSlaveAddress(std::atoi(argv[2])));
    return 0;
  }
  if (!std::strcmp(mode, "exposure")) {
    dump_regs("regs", s.getExposureRegisters(std::atoi(argv[2]), std::atoi(argv[3]), std::atoi(argv[4]) != 0));
    return 0;
  }
  if (!std::strcmp(mode, "score")) {
    std::printf("%.6f\n", s.getExposureScore(std::atof(argv[2]), std::atoi(argv[3]), std::atoi(argv[4]), (float)std::atof(argv[5]), std::atoi(argv[6])));
    return 0;
  }
  std::printf("image_sensor=%d\nnum=%d\n", (int)s.image_sensor, s.num());
  std::printf("pixel_size_mm=%.4f\ndata_word=%d\n", s.pixel_size_mm, (int)s.data_word);
  std::printf("frame_width=%u\nframe_height=%u\nframe_stride=%u\n", s.frame_width, s.frame_height, s.frame_stride);
  std::printf("extra_height=%u\nregisters_offset=%d\nframe_offset=%u\nstats_offset=%d\nhdr_offset=%d\n", s.extra_height, s.registers_offset, s.frame_offset, s.stats_offset, s.hdr_offset);
  std::printf("probe_reg_addr=%x\nprobe_expected_data=%x\n", s.probe_reg_addr, s.probe_expected_data);
  std::printf("bits_per_pixel=%u\nbayer_pattern=%u\nmipi_format=%u\nframe_data_type=%x\nmclk_frequency=%u\nreadout_time_ns=%u\n",
              s.bits_per_pixel, s.bayer_pattern, s.mipi_format, s.frame_data_type, s.mclk_frequency, s.readout_time_ns);
  std::printf("dc_gain_factor=%.4f\ndc_gain_min_weight=%d\ndc_gain_max_weight=%d\ndc_gain_on_grey=%.4f\ndc_gain_off_grey=%.4f\n",
              s.dc_gain_factor, s.dc_gain_min_weight, s.dc_gain_max_weight, s.dc_gain_on_grey, s.dc_gain_off_grey);
  std::printf("exposure_time_min=%d\nexposure_time_max=%d\n", s.exposure_time_min, s.exposure_time_max);
  std::printf("analog_gain_min_idx=%d\nanalog_gain_rec_idx=%d\nanalog_gain_max_idx=%d\nanalog_gain_cost_delta=%d\nanalog_gain_cost_low=%.4f\nanalog_gain_cost_high=%.4f\n",
              s.analog_gain_min_idx, s.analog_gain_rec_idx, s.analog_gain_max_idx, s.analog_gain_cost_delta, s.analog_gain_cost_low, s.analog_gain_cost_high);
  std::printf("gains=");
  for (int i = 0; i <= s.analog_gain_max_idx; i++) std::printf("%s%.6f", i ? "," : "", s.sensor_analog_gains[i]);
  std::printf("\nmin_ev=%.4f\nmax_ev=%.4f\ntarget_grey_factor=%.4f\nblack_level=%u\n", s.min_ev, s.max_ev, s.target_grey_factor, s.black_level);
  std::printf("ev_scale=%.4f\nout_scale=%d\n", s.ev_scale, s.out_scale);
  dump_vec("ccm", s.color_correct_matrix);
  dump_vec("gamma_lut_rgb", s.gamma_lut_rgb);
  dump_vec("linearization_lut", s.linearization_lut);
  dump_vec("linearization_pts", s.linearization_pts);
  std::printf("vignetting_len=%zu\n", s.vignetting_lut.size());
  dump_vec("vignetting_lut", s.vignetting_lut);
  dump_regs("start_reg_array", s.start_reg_array);
  std::printf("init_reg_array_len=%zu\n", s.init_reg_array.size());
  dump_regs("init_reg_array", s.init_reg_array);
  return 0;
}
