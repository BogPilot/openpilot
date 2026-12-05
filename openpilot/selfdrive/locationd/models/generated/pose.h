#pragma once
#include "rednose/helpers/ekf.h"
extern "C" {
void pose_update_4(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void pose_update_10(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void pose_update_13(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void pose_update_14(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void pose_err_fun(double *nom_x, double *delta_x, double *out_9067646029401836016);
void pose_inv_err_fun(double *nom_x, double *true_x, double *out_1392669592985936044);
void pose_H_mod_fun(double *state, double *out_9158927630358945228);
void pose_f_fun(double *state, double dt, double *out_3519700007097509606);
void pose_F_fun(double *state, double dt, double *out_3763704147639007398);
void pose_h_4(double *state, double *unused, double *out_8050058994030739068);
void pose_H_4(double *state, double *unused, double *out_5387120420515037656);
void pose_h_10(double *state, double *unused, double *out_2530964797725671517);
void pose_H_10(double *state, double *unused, double *out_2402982658986477364);
void pose_h_13(double *state, double *unused, double *out_3835643617190704653);
void pose_H_13(double *state, double *unused, double *out_2174846595182704855);
void pose_h_14(double *state, double *unused, double *out_4985911582953356678);
void pose_H_14(double *state, double *unused, double *out_1423879564175553127);
void pose_predict(double *in_x, double *in_P, double *in_Q, double dt);
}