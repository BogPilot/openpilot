#pragma once
#include "rednose/helpers/ekf.h"
extern "C" {
void live_update_4(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void live_update_9(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void live_update_10(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void live_update_12(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void live_update_35(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void live_update_32(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void live_update_13(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void live_update_14(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void live_update_33(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea);
void live_H(double *in_vec, double *out_416006608154356176);
void live_err_fun(double *nom_x, double *delta_x, double *out_3738742623698714432);
void live_inv_err_fun(double *nom_x, double *true_x, double *out_4547605411735909210);
void live_H_mod_fun(double *state, double *out_1977119373191342192);
void live_f_fun(double *state, double dt, double *out_3508499911228556516);
void live_F_fun(double *state, double dt, double *out_9025427038953326348);
void live_h_4(double *state, double *unused, double *out_742883423768135261);
void live_H_4(double *state, double *unused, double *out_4668348157272407278);
void live_h_9(double *state, double *unused, double *out_7725932660896006203);
void live_H_9(double *state, double *unused, double *out_6491176981172696868);
void live_h_10(double *state, double *unused, double *out_8477894566099468675);
void live_H_10(double *state, double *unused, double *out_4159080516213809453);
void live_h_12(double *state, double *unused, double *out_7812004101094231067);
void live_H_12(double *state, double *unused, double *out_1712910219770325718);
void live_h_35(double *state, double *unused, double *out_4025196303994400756);
void live_H_35(double *state, double *unused, double *out_1032652812554687991);
void live_h_32(double *state, double *unused, double *out_9162482470002403456);
void live_H_32(double *state, double *unused, double *out_8166174999585755123);
void live_h_13(double *state, double *unused, double *out_6075372934497533905);
void live_H_13(double *state, double *unused, double *out_3926454441124920731);
void live_h_14(double *state, double *unused, double *out_7725932660896006203);
void live_H_14(double *state, double *unused, double *out_6491176981172696868);
void live_h_33(double *state, double *unused, double *out_7731674771705843979);
void live_H_33(double *state, double *unused, double *out_4183209817193545595);
void live_predict(double *in_x, double *in_P, double *in_Q, double dt);
}