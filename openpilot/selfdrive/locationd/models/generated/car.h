#pragma once
#include "rednose/helpers/ekf.h"
extern "C" {
void car_update_25(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void car_update_24(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void car_update_30(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void car_update_26(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void car_update_27(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void car_update_29(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void car_update_28(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void car_update_31(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void car_err_fun(double *nom_x, double *delta_x, double *out_2368867845401699286);
void car_inv_err_fun(double *nom_x, double *true_x, double *out_3629599041100650955);
void car_H_mod_fun(double *state, double *out_3842126375585001428);
void car_f_fun(double *state, double dt, double *out_5244578203710887771);
void car_F_fun(double *state, double dt, double *out_865914655268171911);
void car_h_25(double *state, double *unused, double *out_6234902125498148602);
void car_H_25(double *state, double *unused, double *out_2893005453556519219);
void car_h_24(double *state, double *unused, double *out_5813941473492394861);
void car_H_24(double *state, double *unused, double *out_664920145245803917);
void car_h_30(double *state, double *unused, double *out_8350158471782901362);
void car_H_30(double *state, double *unused, double *out_7420701783684127417);
void car_h_26(double *state, double *unused, double *out_7677839988858796228);
void car_H_26(double *state, double *unused, double *out_6634508772430575443);
void car_h_27(double *state, double *unused, double *out_4544454290762467642);
void car_H_27(double *state, double *unused, double *out_5197107712500184200);
void car_h_29(double *state, double *unused, double *out_3697544084512801108);
void car_H_29(double *state, double *unused, double *out_6910470439369735233);
void car_h_28(double *state, double *unused, double *out_1507668239318134957);
void car_H_28(double *state, double *unused, double *out_4946840167804408982);
void car_h_31(double *state, double *unused, double *out_6313616249451972933);
void car_H_31(double *state, double *unused, double *out_2862359491679558791);
void car_predict(double *in_x, double *in_P, double *in_Q, double dt);
void car_set_rotational_inertia(double x);
void car_set_center_to_front(double x);
void car_set_center_to_rear(double x);
void car_set_stiffness_front(double x);
void car_set_stiffness_rear(double x);
}