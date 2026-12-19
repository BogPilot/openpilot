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
void car_err_fun(double *nom_x, double *delta_x, double *out_3416132602155924476);
void car_inv_err_fun(double *nom_x, double *true_x, double *out_169964586276522230);
void car_H_mod_fun(double *state, double *out_9159347319026665498);
void car_f_fun(double *state, double dt, double *out_2361706241053013187);
void car_F_fun(double *state, double dt, double *out_7833708970991022757);
void car_h_25(double *state, double *unused, double *out_4071926554182390842);
void car_H_25(double *state, double *unused, double *out_9008868320898015614);
void car_h_24(double *state, double *unused, double *out_5515076732582473760);
void car_H_24(double *state, double *unused, double *out_2807835641046854188);
void car_h_30(double *state, double *unused, double *out_4347120616466896731);
void car_H_30(double *state, double *unused, double *out_8879529373754775544);
void car_h_26(double *state, double *unused, double *out_654552651193948914);
void car_H_26(double *state, double *unused, double *out_5267365002023959390);
void car_h_27(double *state, double *unused, double *out_2327114963231458304);
void car_H_27(double *state, double *unused, double *out_6704766061954350633);
void car_h_29(double *state, double *unused, double *out_7622968429214353320);
void car_H_29(double *state, double *unused, double *out_9056983355640383888);
void car_h_28(double *state, double *unused, double *out_5892882148671924724);
void car_H_28(double *state, double *unused, double *out_4307361700999637154);
void car_h_31(double *state, double *unused, double *out_7171601562541174804);
void car_H_31(double *state, double *unused, double *out_9039514282774976042);
void car_predict(double *in_x, double *in_P, double *in_Q, double dt);
void car_set_mass(double x);
void car_set_rotational_inertia(double x);
void car_set_center_to_front(double x);
void car_set_center_to_rear(double x);
void car_set_stiffness_front(double x);
void car_set_stiffness_rear(double x);
}