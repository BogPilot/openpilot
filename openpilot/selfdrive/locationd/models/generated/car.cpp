#include "car.h"

namespace {
#define DIM 9
#define EDIM 9
#define MEDIM 9
typedef void (*Hfun)(double *, double *, double *);

double rotational_inertia;

void set_rotational_inertia(double x){ rotational_inertia = x;}

double center_to_front;

void set_center_to_front(double x){ center_to_front = x;}

double center_to_rear;

void set_center_to_rear(double x){ center_to_rear = x;}

double stiffness_front;

void set_stiffness_front(double x){ stiffness_front = x;}

double stiffness_rear;

void set_stiffness_rear(double x){ stiffness_rear = x;}
const static double MAHA_THRESH_25 = 3.8414588206941227;
const static double MAHA_THRESH_24 = 5.991464547107981;
const static double MAHA_THRESH_30 = 3.8414588206941227;
const static double MAHA_THRESH_26 = 3.8414588206941227;
const static double MAHA_THRESH_27 = 3.8414588206941227;
const static double MAHA_THRESH_29 = 3.8414588206941227;
const static double MAHA_THRESH_28 = 3.8414588206941227;
const static double MAHA_THRESH_31 = 3.8414588206941227;

/******************************************************************************
 *                      Code generated with SymPy 1.14.0                      *
 *                                                                            *
 *              See http://www.sympy.org/ for more information.               *
 *                                                                            *
 *                         This file is part of 'ekf'                         *
 ******************************************************************************/
void err_fun(double *nom_x, double *delta_x, double *out_2368867845401699286) {
   out_2368867845401699286[0] = delta_x[0] + nom_x[0];
   out_2368867845401699286[1] = delta_x[1] + nom_x[1];
   out_2368867845401699286[2] = delta_x[2] + nom_x[2];
   out_2368867845401699286[3] = delta_x[3] + nom_x[3];
   out_2368867845401699286[4] = delta_x[4] + nom_x[4];
   out_2368867845401699286[5] = delta_x[5] + nom_x[5];
   out_2368867845401699286[6] = delta_x[6] + nom_x[6];
   out_2368867845401699286[7] = delta_x[7] + nom_x[7];
   out_2368867845401699286[8] = delta_x[8] + nom_x[8];
}
void inv_err_fun(double *nom_x, double *true_x, double *out_3629599041100650955) {
   out_3629599041100650955[0] = -nom_x[0] + true_x[0];
   out_3629599041100650955[1] = -nom_x[1] + true_x[1];
   out_3629599041100650955[2] = -nom_x[2] + true_x[2];
   out_3629599041100650955[3] = -nom_x[3] + true_x[3];
   out_3629599041100650955[4] = -nom_x[4] + true_x[4];
   out_3629599041100650955[5] = -nom_x[5] + true_x[5];
   out_3629599041100650955[6] = -nom_x[6] + true_x[6];
   out_3629599041100650955[7] = -nom_x[7] + true_x[7];
   out_3629599041100650955[8] = -nom_x[8] + true_x[8];
}
void H_mod_fun(double *state, double *out_3842126375585001428) {
   out_3842126375585001428[0] = 1.0;
   out_3842126375585001428[1] = 0.0;
   out_3842126375585001428[2] = 0.0;
   out_3842126375585001428[3] = 0.0;
   out_3842126375585001428[4] = 0.0;
   out_3842126375585001428[5] = 0.0;
   out_3842126375585001428[6] = 0.0;
   out_3842126375585001428[7] = 0.0;
   out_3842126375585001428[8] = 0.0;
   out_3842126375585001428[9] = 0.0;
   out_3842126375585001428[10] = 1.0;
   out_3842126375585001428[11] = 0.0;
   out_3842126375585001428[12] = 0.0;
   out_3842126375585001428[13] = 0.0;
   out_3842126375585001428[14] = 0.0;
   out_3842126375585001428[15] = 0.0;
   out_3842126375585001428[16] = 0.0;
   out_3842126375585001428[17] = 0.0;
   out_3842126375585001428[18] = 0.0;
   out_3842126375585001428[19] = 0.0;
   out_3842126375585001428[20] = 1.0;
   out_3842126375585001428[21] = 0.0;
   out_3842126375585001428[22] = 0.0;
   out_3842126375585001428[23] = 0.0;
   out_3842126375585001428[24] = 0.0;
   out_3842126375585001428[25] = 0.0;
   out_3842126375585001428[26] = 0.0;
   out_3842126375585001428[27] = 0.0;
   out_3842126375585001428[28] = 0.0;
   out_3842126375585001428[29] = 0.0;
   out_3842126375585001428[30] = 1.0;
   out_3842126375585001428[31] = 0.0;
   out_3842126375585001428[32] = 0.0;
   out_3842126375585001428[33] = 0.0;
   out_3842126375585001428[34] = 0.0;
   out_3842126375585001428[35] = 0.0;
   out_3842126375585001428[36] = 0.0;
   out_3842126375585001428[37] = 0.0;
   out_3842126375585001428[38] = 0.0;
   out_3842126375585001428[39] = 0.0;
   out_3842126375585001428[40] = 1.0;
   out_3842126375585001428[41] = 0.0;
   out_3842126375585001428[42] = 0.0;
   out_3842126375585001428[43] = 0.0;
   out_3842126375585001428[44] = 0.0;
   out_3842126375585001428[45] = 0.0;
   out_3842126375585001428[46] = 0.0;
   out_3842126375585001428[47] = 0.0;
   out_3842126375585001428[48] = 0.0;
   out_3842126375585001428[49] = 0.0;
   out_3842126375585001428[50] = 1.0;
   out_3842126375585001428[51] = 0.0;
   out_3842126375585001428[52] = 0.0;
   out_3842126375585001428[53] = 0.0;
   out_3842126375585001428[54] = 0.0;
   out_3842126375585001428[55] = 0.0;
   out_3842126375585001428[56] = 0.0;
   out_3842126375585001428[57] = 0.0;
   out_3842126375585001428[58] = 0.0;
   out_3842126375585001428[59] = 0.0;
   out_3842126375585001428[60] = 1.0;
   out_3842126375585001428[61] = 0.0;
   out_3842126375585001428[62] = 0.0;
   out_3842126375585001428[63] = 0.0;
   out_3842126375585001428[64] = 0.0;
   out_3842126375585001428[65] = 0.0;
   out_3842126375585001428[66] = 0.0;
   out_3842126375585001428[67] = 0.0;
   out_3842126375585001428[68] = 0.0;
   out_3842126375585001428[69] = 0.0;
   out_3842126375585001428[70] = 1.0;
   out_3842126375585001428[71] = 0.0;
   out_3842126375585001428[72] = 0.0;
   out_3842126375585001428[73] = 0.0;
   out_3842126375585001428[74] = 0.0;
   out_3842126375585001428[75] = 0.0;
   out_3842126375585001428[76] = 0.0;
   out_3842126375585001428[77] = 0.0;
   out_3842126375585001428[78] = 0.0;
   out_3842126375585001428[79] = 0.0;
   out_3842126375585001428[80] = 1.0;
}
void f_fun(double *state, double dt, double *out_5244578203710887771) {
   out_5244578203710887771[0] = state[0];
   out_5244578203710887771[1] = state[1];
   out_5244578203710887771[2] = state[2];
   out_5244578203710887771[3] = state[3];
   out_5244578203710887771[4] = state[4];
   out_5244578203710887771[5] = dt*(stiffness_front*(-state[2] - state[3] + state[7])*state[0]/state[1] + (-stiffness_front*state[0] - stiffness_rear*state[0])*state[5]/state[4] + ((-center_to_front*stiffness_front*state[0] + center_to_rear*stiffness_rear*state[0])/state[4] - state[4])*state[6] - 9.8100000000000005*state[8]) + state[5];
   out_5244578203710887771[6] = dt*(center_to_front*stiffness_front*(-state[2] - state[3] + state[7])*state[0]/(rotational_inertia*state[1]) + (-center_to_front*stiffness_front*state[0] + center_to_rear*stiffness_rear*state[0])*state[5]/(rotational_inertia*state[4]) + (-pow(center_to_front, 2)*stiffness_front*state[0] - pow(center_to_rear, 2)*stiffness_rear*state[0])*state[6]/(rotational_inertia*state[4])) + state[6];
   out_5244578203710887771[7] = state[7];
   out_5244578203710887771[8] = state[8];
}
void F_fun(double *state, double dt, double *out_865914655268171911) {
   out_865914655268171911[0] = 1;
   out_865914655268171911[1] = 0;
   out_865914655268171911[2] = 0;
   out_865914655268171911[3] = 0;
   out_865914655268171911[4] = 0;
   out_865914655268171911[5] = 0;
   out_865914655268171911[6] = 0;
   out_865914655268171911[7] = 0;
   out_865914655268171911[8] = 0;
   out_865914655268171911[9] = 0;
   out_865914655268171911[10] = 1;
   out_865914655268171911[11] = 0;
   out_865914655268171911[12] = 0;
   out_865914655268171911[13] = 0;
   out_865914655268171911[14] = 0;
   out_865914655268171911[15] = 0;
   out_865914655268171911[16] = 0;
   out_865914655268171911[17] = 0;
   out_865914655268171911[18] = 0;
   out_865914655268171911[19] = 0;
   out_865914655268171911[20] = 1;
   out_865914655268171911[21] = 0;
   out_865914655268171911[22] = 0;
   out_865914655268171911[23] = 0;
   out_865914655268171911[24] = 0;
   out_865914655268171911[25] = 0;
   out_865914655268171911[26] = 0;
   out_865914655268171911[27] = 0;
   out_865914655268171911[28] = 0;
   out_865914655268171911[29] = 0;
   out_865914655268171911[30] = 1;
   out_865914655268171911[31] = 0;
   out_865914655268171911[32] = 0;
   out_865914655268171911[33] = 0;
   out_865914655268171911[34] = 0;
   out_865914655268171911[35] = 0;
   out_865914655268171911[36] = 0;
   out_865914655268171911[37] = 0;
   out_865914655268171911[38] = 0;
   out_865914655268171911[39] = 0;
   out_865914655268171911[40] = 1;
   out_865914655268171911[41] = 0;
   out_865914655268171911[42] = 0;
   out_865914655268171911[43] = 0;
   out_865914655268171911[44] = 0;
   out_865914655268171911[45] = dt*(stiffness_front*(-state[2] - state[3] + state[7])/state[1] + (-stiffness_front - stiffness_rear)*state[5]/state[4] + (-center_to_front*stiffness_front + center_to_rear*stiffness_rear)*state[6]/state[4]);
   out_865914655268171911[46] = -dt*stiffness_front*(-state[2] - state[3] + state[7])*state[0]/pow(state[1], 2);
   out_865914655268171911[47] = -dt*stiffness_front*state[0]/state[1];
   out_865914655268171911[48] = -dt*stiffness_front*state[0]/state[1];
   out_865914655268171911[49] = dt*(-(-stiffness_front*state[0] - stiffness_rear*state[0])*state[5]/pow(state[4], 2) + (-(-center_to_front*stiffness_front*state[0] + center_to_rear*stiffness_rear*state[0])/pow(state[4], 2) - 1)*state[6]);
   out_865914655268171911[50] = dt*(-stiffness_front*state[0] - stiffness_rear*state[0])/state[4] + 1;
   out_865914655268171911[51] = dt*((-center_to_front*stiffness_front*state[0] + center_to_rear*stiffness_rear*state[0])/state[4] - state[4]);
   out_865914655268171911[52] = dt*stiffness_front*state[0]/state[1];
   out_865914655268171911[53] = -9.8100000000000005*dt;
   out_865914655268171911[54] = dt*(center_to_front*stiffness_front*(-state[2] - state[3] + state[7])/(rotational_inertia*state[1]) + (-center_to_front*stiffness_front + center_to_rear*stiffness_rear)*state[5]/(rotational_inertia*state[4]) + (-pow(center_to_front, 2)*stiffness_front - pow(center_to_rear, 2)*stiffness_rear)*state[6]/(rotational_inertia*state[4]));
   out_865914655268171911[55] = -center_to_front*dt*stiffness_front*(-state[2] - state[3] + state[7])*state[0]/(rotational_inertia*pow(state[1], 2));
   out_865914655268171911[56] = -center_to_front*dt*stiffness_front*state[0]/(rotational_inertia*state[1]);
   out_865914655268171911[57] = -center_to_front*dt*stiffness_front*state[0]/(rotational_inertia*state[1]);
   out_865914655268171911[58] = dt*(-(-center_to_front*stiffness_front*state[0] + center_to_rear*stiffness_rear*state[0])*state[5]/(rotational_inertia*pow(state[4], 2)) - (-pow(center_to_front, 2)*stiffness_front*state[0] - pow(center_to_rear, 2)*stiffness_rear*state[0])*state[6]/(rotational_inertia*pow(state[4], 2)));
   out_865914655268171911[59] = dt*(-center_to_front*stiffness_front*state[0] + center_to_rear*stiffness_rear*state[0])/(rotational_inertia*state[4]);
   out_865914655268171911[60] = dt*(-pow(center_to_front, 2)*stiffness_front*state[0] - pow(center_to_rear, 2)*stiffness_rear*state[0])/(rotational_inertia*state[4]) + 1;
   out_865914655268171911[61] = center_to_front*dt*stiffness_front*state[0]/(rotational_inertia*state[1]);
   out_865914655268171911[62] = 0;
   out_865914655268171911[63] = 0;
   out_865914655268171911[64] = 0;
   out_865914655268171911[65] = 0;
   out_865914655268171911[66] = 0;
   out_865914655268171911[67] = 0;
   out_865914655268171911[68] = 0;
   out_865914655268171911[69] = 0;
   out_865914655268171911[70] = 1;
   out_865914655268171911[71] = 0;
   out_865914655268171911[72] = 0;
   out_865914655268171911[73] = 0;
   out_865914655268171911[74] = 0;
   out_865914655268171911[75] = 0;
   out_865914655268171911[76] = 0;
   out_865914655268171911[77] = 0;
   out_865914655268171911[78] = 0;
   out_865914655268171911[79] = 0;
   out_865914655268171911[80] = 1;
}
void h_25(double *state, double *unused, double *out_6234902125498148602) {
   out_6234902125498148602[0] = state[6];
}
void H_25(double *state, double *unused, double *out_2893005453556519219) {
   out_2893005453556519219[0] = 0;
   out_2893005453556519219[1] = 0;
   out_2893005453556519219[2] = 0;
   out_2893005453556519219[3] = 0;
   out_2893005453556519219[4] = 0;
   out_2893005453556519219[5] = 0;
   out_2893005453556519219[6] = 1;
   out_2893005453556519219[7] = 0;
   out_2893005453556519219[8] = 0;
}
void h_24(double *state, double *unused, double *out_5813941473492394861) {
   out_5813941473492394861[0] = state[4];
   out_5813941473492394861[1] = state[5];
}
void H_24(double *state, double *unused, double *out_664920145245803917) {
   out_664920145245803917[0] = 0;
   out_664920145245803917[1] = 0;
   out_664920145245803917[2] = 0;
   out_664920145245803917[3] = 0;
   out_664920145245803917[4] = 1;
   out_664920145245803917[5] = 0;
   out_664920145245803917[6] = 0;
   out_664920145245803917[7] = 0;
   out_664920145245803917[8] = 0;
   out_664920145245803917[9] = 0;
   out_664920145245803917[10] = 0;
   out_664920145245803917[11] = 0;
   out_664920145245803917[12] = 0;
   out_664920145245803917[13] = 0;
   out_664920145245803917[14] = 1;
   out_664920145245803917[15] = 0;
   out_664920145245803917[16] = 0;
   out_664920145245803917[17] = 0;
}
void h_30(double *state, double *unused, double *out_8350158471782901362) {
   out_8350158471782901362[0] = state[4];
}
void H_30(double *state, double *unused, double *out_7420701783684127417) {
   out_7420701783684127417[0] = 0;
   out_7420701783684127417[1] = 0;
   out_7420701783684127417[2] = 0;
   out_7420701783684127417[3] = 0;
   out_7420701783684127417[4] = 1;
   out_7420701783684127417[5] = 0;
   out_7420701783684127417[6] = 0;
   out_7420701783684127417[7] = 0;
   out_7420701783684127417[8] = 0;
}
void h_26(double *state, double *unused, double *out_7677839988858796228) {
   out_7677839988858796228[0] = state[7];
}
void H_26(double *state, double *unused, double *out_6634508772430575443) {
   out_6634508772430575443[0] = 0;
   out_6634508772430575443[1] = 0;
   out_6634508772430575443[2] = 0;
   out_6634508772430575443[3] = 0;
   out_6634508772430575443[4] = 0;
   out_6634508772430575443[5] = 0;
   out_6634508772430575443[6] = 0;
   out_6634508772430575443[7] = 1;
   out_6634508772430575443[8] = 0;
}
void h_27(double *state, double *unused, double *out_4544454290762467642) {
   out_4544454290762467642[0] = state[3];
}
void H_27(double *state, double *unused, double *out_5197107712500184200) {
   out_5197107712500184200[0] = 0;
   out_5197107712500184200[1] = 0;
   out_5197107712500184200[2] = 0;
   out_5197107712500184200[3] = 1;
   out_5197107712500184200[4] = 0;
   out_5197107712500184200[5] = 0;
   out_5197107712500184200[6] = 0;
   out_5197107712500184200[7] = 0;
   out_5197107712500184200[8] = 0;
}
void h_29(double *state, double *unused, double *out_3697544084512801108) {
   out_3697544084512801108[0] = state[1];
}
void H_29(double *state, double *unused, double *out_6910470439369735233) {
   out_6910470439369735233[0] = 0;
   out_6910470439369735233[1] = 1;
   out_6910470439369735233[2] = 0;
   out_6910470439369735233[3] = 0;
   out_6910470439369735233[4] = 0;
   out_6910470439369735233[5] = 0;
   out_6910470439369735233[6] = 0;
   out_6910470439369735233[7] = 0;
   out_6910470439369735233[8] = 0;
}
void h_28(double *state, double *unused, double *out_1507668239318134957) {
   out_1507668239318134957[0] = state[0];
}
void H_28(double *state, double *unused, double *out_4946840167804408982) {
   out_4946840167804408982[0] = 1;
   out_4946840167804408982[1] = 0;
   out_4946840167804408982[2] = 0;
   out_4946840167804408982[3] = 0;
   out_4946840167804408982[4] = 0;
   out_4946840167804408982[5] = 0;
   out_4946840167804408982[6] = 0;
   out_4946840167804408982[7] = 0;
   out_4946840167804408982[8] = 0;
}
void h_31(double *state, double *unused, double *out_6313616249451972933) {
   out_6313616249451972933[0] = state[8];
}
void H_31(double *state, double *unused, double *out_2862359491679558791) {
   out_2862359491679558791[0] = 0;
   out_2862359491679558791[1] = 0;
   out_2862359491679558791[2] = 0;
   out_2862359491679558791[3] = 0;
   out_2862359491679558791[4] = 0;
   out_2862359491679558791[5] = 0;
   out_2862359491679558791[6] = 0;
   out_2862359491679558791[7] = 0;
   out_2862359491679558791[8] = 1;
}
#include <eigen3/Eigen/Dense>
#include <iostream>

typedef Eigen::Matrix<double, DIM, DIM, Eigen::RowMajor> DDM;
typedef Eigen::Matrix<double, EDIM, EDIM, Eigen::RowMajor> EEM;
typedef Eigen::Matrix<double, DIM, EDIM, Eigen::RowMajor> DEM;

void predict(double *in_x, double *in_P, double *in_Q, double dt) {
  typedef Eigen::Matrix<double, MEDIM, MEDIM, Eigen::RowMajor> RRM;

  double nx[DIM] = {0};
  double in_F[EDIM*EDIM] = {0};

  // functions from sympy
  f_fun(in_x, dt, nx);
  F_fun(in_x, dt, in_F);


  EEM F(in_F);
  EEM P(in_P);
  EEM Q(in_Q);

  RRM F_main = F.topLeftCorner(MEDIM, MEDIM);
  P.topLeftCorner(MEDIM, MEDIM) = (F_main * P.topLeftCorner(MEDIM, MEDIM)) * F_main.transpose();
  P.topRightCorner(MEDIM, EDIM - MEDIM) = F_main * P.topRightCorner(MEDIM, EDIM - MEDIM);
  P.bottomLeftCorner(EDIM - MEDIM, MEDIM) = P.bottomLeftCorner(EDIM - MEDIM, MEDIM) * F_main.transpose();

  P = P + dt*Q;

  // copy out state
  memcpy(in_x, nx, DIM * sizeof(double));
  memcpy(in_P, P.data(), EDIM * EDIM * sizeof(double));
}

// note: extra_args dim only correct when null space projecting
// otherwise 1
template <int ZDIM, int EADIM, bool MAHA_TEST>
void update(double *in_x, double *in_P, Hfun h_fun, Hfun H_fun, Hfun Hea_fun, double *in_z, double *in_R, double *in_ea, double MAHA_THRESHOLD) {
  typedef Eigen::Matrix<double, ZDIM, ZDIM, Eigen::RowMajor> ZZM;
  typedef Eigen::Matrix<double, ZDIM, DIM, Eigen::RowMajor> ZDM;
  typedef Eigen::Matrix<double, Eigen::Dynamic, EDIM, Eigen::RowMajor> XEM;
  //typedef Eigen::Matrix<double, EDIM, ZDIM, Eigen::RowMajor> EZM;
  typedef Eigen::Matrix<double, Eigen::Dynamic, 1> X1M;
  typedef Eigen::Matrix<double, Eigen::Dynamic, Eigen::Dynamic, Eigen::RowMajor> XXM;

  double in_hx[ZDIM] = {0};
  double in_H[ZDIM * DIM] = {0};
  double in_H_mod[EDIM * DIM] = {0};
  double delta_x[EDIM] = {0};
  double x_new[DIM] = {0};


  // state x, P
  Eigen::Matrix<double, ZDIM, 1> z(in_z);
  EEM P(in_P);
  ZZM pre_R(in_R);

  // functions from sympy
  h_fun(in_x, in_ea, in_hx);
  H_fun(in_x, in_ea, in_H);
  ZDM pre_H(in_H);

  // get y (y = z - hx)
  Eigen::Matrix<double, ZDIM, 1> pre_y(in_hx); pre_y = z - pre_y;
  X1M y; XXM H; XXM R;
  if (Hea_fun){
    typedef Eigen::Matrix<double, ZDIM, EADIM, Eigen::RowMajor> ZAM;
    double in_Hea[ZDIM * EADIM] = {0};
    Hea_fun(in_x, in_ea, in_Hea);
    ZAM Hea(in_Hea);
    XXM A = Hea.transpose().fullPivLu().kernel();


    y = A.transpose() * pre_y;
    H = A.transpose() * pre_H;
    R = A.transpose() * pre_R * A;
  } else {
    y = pre_y;
    H = pre_H;
    R = pre_R;
  }
  // get modified H
  H_mod_fun(in_x, in_H_mod);
  DEM H_mod(in_H_mod);
  XEM H_err = H * H_mod;

  // Do mahalobis distance test
  if (MAHA_TEST){
    XXM a = (H_err * P * H_err.transpose() + R).inverse();
    double maha_dist = y.transpose() * a * y;
    if (maha_dist > MAHA_THRESHOLD){
      R = 1.0e16 * R;
    }
  }

  // Outlier resilient weighting
  double weight = 1;//(1.5)/(1 + y.squaredNorm()/R.sum());

  // kalman gains and I_KH
  XXM S = ((H_err * P) * H_err.transpose()) + R/weight;
  XEM KT = S.fullPivLu().solve(H_err * P.transpose());
  //EZM K = KT.transpose(); TODO: WHY DOES THIS NOT COMPILE?
  //EZM K = S.fullPivLu().solve(H_err * P.transpose()).transpose();
  //std::cout << "Here is the matrix rot:\n" << K << std::endl;
  EEM I_KH = Eigen::Matrix<double, EDIM, EDIM>::Identity() - (KT.transpose() * H_err);

  // update state by injecting dx
  Eigen::Matrix<double, EDIM, 1> dx(delta_x);
  dx  = (KT.transpose() * y);
  memcpy(delta_x, dx.data(), EDIM * sizeof(double));
  err_fun(in_x, delta_x, x_new);
  Eigen::Matrix<double, DIM, 1> x(x_new);

  // update cov
  P = ((I_KH * P) * I_KH.transpose()) + ((KT.transpose() * R) * KT);

  // copy out state
  memcpy(in_x, x.data(), DIM * sizeof(double));
  memcpy(in_P, P.data(), EDIM * EDIM * sizeof(double));
  memcpy(in_z, y.data(), y.rows() * sizeof(double));
}




}
extern "C" {

void car_update_25(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea) {
  update<1, 3, 0>(in_x, in_P, h_25, H_25, NULL, in_z, in_R, in_ea, MAHA_THRESH_25);
}
void car_update_24(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea) {
  update<2, 3, 0>(in_x, in_P, h_24, H_24, NULL, in_z, in_R, in_ea, MAHA_THRESH_24);
}
void car_update_30(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea) {
  update<1, 3, 0>(in_x, in_P, h_30, H_30, NULL, in_z, in_R, in_ea, MAHA_THRESH_30);
}
void car_update_26(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea) {
  update<1, 3, 0>(in_x, in_P, h_26, H_26, NULL, in_z, in_R, in_ea, MAHA_THRESH_26);
}
void car_update_27(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea) {
  update<1, 3, 0>(in_x, in_P, h_27, H_27, NULL, in_z, in_R, in_ea, MAHA_THRESH_27);
}
void car_update_29(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea) {
  update<1, 3, 0>(in_x, in_P, h_29, H_29, NULL, in_z, in_R, in_ea, MAHA_THRESH_29);
}
void car_update_28(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea) {
  update<1, 3, 0>(in_x, in_P, h_28, H_28, NULL, in_z, in_R, in_ea, MAHA_THRESH_28);
}
void car_update_31(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea) {
  update<1, 3, 0>(in_x, in_P, h_31, H_31, NULL, in_z, in_R, in_ea, MAHA_THRESH_31);
}
void car_err_fun(double *nom_x, double *delta_x, double *out_2368867845401699286) {
  err_fun(nom_x, delta_x, out_2368867845401699286);
}
void car_inv_err_fun(double *nom_x, double *true_x, double *out_3629599041100650955) {
  inv_err_fun(nom_x, true_x, out_3629599041100650955);
}
void car_H_mod_fun(double *state, double *out_3842126375585001428) {
  H_mod_fun(state, out_3842126375585001428);
}
void car_f_fun(double *state, double dt, double *out_5244578203710887771) {
  f_fun(state,  dt, out_5244578203710887771);
}
void car_F_fun(double *state, double dt, double *out_865914655268171911) {
  F_fun(state,  dt, out_865914655268171911);
}
void car_h_25(double *state, double *unused, double *out_6234902125498148602) {
  h_25(state, unused, out_6234902125498148602);
}
void car_H_25(double *state, double *unused, double *out_2893005453556519219) {
  H_25(state, unused, out_2893005453556519219);
}
void car_h_24(double *state, double *unused, double *out_5813941473492394861) {
  h_24(state, unused, out_5813941473492394861);
}
void car_H_24(double *state, double *unused, double *out_664920145245803917) {
  H_24(state, unused, out_664920145245803917);
}
void car_h_30(double *state, double *unused, double *out_8350158471782901362) {
  h_30(state, unused, out_8350158471782901362);
}
void car_H_30(double *state, double *unused, double *out_7420701783684127417) {
  H_30(state, unused, out_7420701783684127417);
}
void car_h_26(double *state, double *unused, double *out_7677839988858796228) {
  h_26(state, unused, out_7677839988858796228);
}
void car_H_26(double *state, double *unused, double *out_6634508772430575443) {
  H_26(state, unused, out_6634508772430575443);
}
void car_h_27(double *state, double *unused, double *out_4544454290762467642) {
  h_27(state, unused, out_4544454290762467642);
}
void car_H_27(double *state, double *unused, double *out_5197107712500184200) {
  H_27(state, unused, out_5197107712500184200);
}
void car_h_29(double *state, double *unused, double *out_3697544084512801108) {
  h_29(state, unused, out_3697544084512801108);
}
void car_H_29(double *state, double *unused, double *out_6910470439369735233) {
  H_29(state, unused, out_6910470439369735233);
}
void car_h_28(double *state, double *unused, double *out_1507668239318134957) {
  h_28(state, unused, out_1507668239318134957);
}
void car_H_28(double *state, double *unused, double *out_4946840167804408982) {
  H_28(state, unused, out_4946840167804408982);
}
void car_h_31(double *state, double *unused, double *out_6313616249451972933) {
  h_31(state, unused, out_6313616249451972933);
}
void car_H_31(double *state, double *unused, double *out_2862359491679558791) {
  H_31(state, unused, out_2862359491679558791);
}
void car_predict(double *in_x, double *in_P, double *in_Q, double dt) {
  predict(in_x, in_P, in_Q, dt);
}
void car_set_rotational_inertia(double x) {
  set_rotational_inertia(x);
}
void car_set_center_to_front(double x) {
  set_center_to_front(x);
}
void car_set_center_to_rear(double x) {
  set_center_to_rear(x);
}
void car_set_stiffness_front(double x) {
  set_stiffness_front(x);
}
void car_set_stiffness_rear(double x) {
  set_stiffness_rear(x);
}
}

const EKF car = {
  .name = "car",
  .kinds = { 25, 24, 30, 26, 27, 29, 28, 31 },
  .feature_kinds = {  },
  .f_fun = car_f_fun,
  .F_fun = car_F_fun,
  .err_fun = car_err_fun,
  .inv_err_fun = car_inv_err_fun,
  .H_mod_fun = car_H_mod_fun,
  .predict = car_predict,
  .hs = {
    { 25, car_h_25 },
    { 24, car_h_24 },
    { 30, car_h_30 },
    { 26, car_h_26 },
    { 27, car_h_27 },
    { 29, car_h_29 },
    { 28, car_h_28 },
    { 31, car_h_31 },
  },
  .Hs = {
    { 25, car_H_25 },
    { 24, car_H_24 },
    { 30, car_H_30 },
    { 26, car_H_26 },
    { 27, car_H_27 },
    { 29, car_H_29 },
    { 28, car_H_28 },
    { 31, car_H_31 },
  },
  .updates = {
    { 25, car_update_25 },
    { 24, car_update_24 },
    { 30, car_update_30 },
    { 26, car_update_26 },
    { 27, car_update_27 },
    { 29, car_update_29 },
    { 28, car_update_28 },
    { 31, car_update_31 },
  },
  .Hes = {
  },
  .sets = {
    { "rotational_inertia", car_set_rotational_inertia },
    { "center_to_front", car_set_center_to_front },
    { "center_to_rear", car_set_center_to_rear },
    { "stiffness_front", car_set_stiffness_front },
    { "stiffness_rear", car_set_stiffness_rear },
  },
  .extra_routines = {
  },
};

ekf_lib_init(car)
