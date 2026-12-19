#include "car.h"

namespace {
#define DIM 9
#define EDIM 9
#define MEDIM 9
typedef void (*Hfun)(double *, double *, double *);

double mass;

void set_mass(double x){ mass = x;}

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
 *                       Code generated with SymPy 1.12                       *
 *                                                                            *
 *              See http://www.sympy.org/ for more information.               *
 *                                                                            *
 *                         This file is part of 'ekf'                         *
 ******************************************************************************/
void err_fun(double *nom_x, double *delta_x, double *out_3416132602155924476) {
   out_3416132602155924476[0] = delta_x[0] + nom_x[0];
   out_3416132602155924476[1] = delta_x[1] + nom_x[1];
   out_3416132602155924476[2] = delta_x[2] + nom_x[2];
   out_3416132602155924476[3] = delta_x[3] + nom_x[3];
   out_3416132602155924476[4] = delta_x[4] + nom_x[4];
   out_3416132602155924476[5] = delta_x[5] + nom_x[5];
   out_3416132602155924476[6] = delta_x[6] + nom_x[6];
   out_3416132602155924476[7] = delta_x[7] + nom_x[7];
   out_3416132602155924476[8] = delta_x[8] + nom_x[8];
}
void inv_err_fun(double *nom_x, double *true_x, double *out_169964586276522230) {
   out_169964586276522230[0] = -nom_x[0] + true_x[0];
   out_169964586276522230[1] = -nom_x[1] + true_x[1];
   out_169964586276522230[2] = -nom_x[2] + true_x[2];
   out_169964586276522230[3] = -nom_x[3] + true_x[3];
   out_169964586276522230[4] = -nom_x[4] + true_x[4];
   out_169964586276522230[5] = -nom_x[5] + true_x[5];
   out_169964586276522230[6] = -nom_x[6] + true_x[6];
   out_169964586276522230[7] = -nom_x[7] + true_x[7];
   out_169964586276522230[8] = -nom_x[8] + true_x[8];
}
void H_mod_fun(double *state, double *out_9159347319026665498) {
   out_9159347319026665498[0] = 1.0;
   out_9159347319026665498[1] = 0;
   out_9159347319026665498[2] = 0;
   out_9159347319026665498[3] = 0;
   out_9159347319026665498[4] = 0;
   out_9159347319026665498[5] = 0;
   out_9159347319026665498[6] = 0;
   out_9159347319026665498[7] = 0;
   out_9159347319026665498[8] = 0;
   out_9159347319026665498[9] = 0;
   out_9159347319026665498[10] = 1.0;
   out_9159347319026665498[11] = 0;
   out_9159347319026665498[12] = 0;
   out_9159347319026665498[13] = 0;
   out_9159347319026665498[14] = 0;
   out_9159347319026665498[15] = 0;
   out_9159347319026665498[16] = 0;
   out_9159347319026665498[17] = 0;
   out_9159347319026665498[18] = 0;
   out_9159347319026665498[19] = 0;
   out_9159347319026665498[20] = 1.0;
   out_9159347319026665498[21] = 0;
   out_9159347319026665498[22] = 0;
   out_9159347319026665498[23] = 0;
   out_9159347319026665498[24] = 0;
   out_9159347319026665498[25] = 0;
   out_9159347319026665498[26] = 0;
   out_9159347319026665498[27] = 0;
   out_9159347319026665498[28] = 0;
   out_9159347319026665498[29] = 0;
   out_9159347319026665498[30] = 1.0;
   out_9159347319026665498[31] = 0;
   out_9159347319026665498[32] = 0;
   out_9159347319026665498[33] = 0;
   out_9159347319026665498[34] = 0;
   out_9159347319026665498[35] = 0;
   out_9159347319026665498[36] = 0;
   out_9159347319026665498[37] = 0;
   out_9159347319026665498[38] = 0;
   out_9159347319026665498[39] = 0;
   out_9159347319026665498[40] = 1.0;
   out_9159347319026665498[41] = 0;
   out_9159347319026665498[42] = 0;
   out_9159347319026665498[43] = 0;
   out_9159347319026665498[44] = 0;
   out_9159347319026665498[45] = 0;
   out_9159347319026665498[46] = 0;
   out_9159347319026665498[47] = 0;
   out_9159347319026665498[48] = 0;
   out_9159347319026665498[49] = 0;
   out_9159347319026665498[50] = 1.0;
   out_9159347319026665498[51] = 0;
   out_9159347319026665498[52] = 0;
   out_9159347319026665498[53] = 0;
   out_9159347319026665498[54] = 0;
   out_9159347319026665498[55] = 0;
   out_9159347319026665498[56] = 0;
   out_9159347319026665498[57] = 0;
   out_9159347319026665498[58] = 0;
   out_9159347319026665498[59] = 0;
   out_9159347319026665498[60] = 1.0;
   out_9159347319026665498[61] = 0;
   out_9159347319026665498[62] = 0;
   out_9159347319026665498[63] = 0;
   out_9159347319026665498[64] = 0;
   out_9159347319026665498[65] = 0;
   out_9159347319026665498[66] = 0;
   out_9159347319026665498[67] = 0;
   out_9159347319026665498[68] = 0;
   out_9159347319026665498[69] = 0;
   out_9159347319026665498[70] = 1.0;
   out_9159347319026665498[71] = 0;
   out_9159347319026665498[72] = 0;
   out_9159347319026665498[73] = 0;
   out_9159347319026665498[74] = 0;
   out_9159347319026665498[75] = 0;
   out_9159347319026665498[76] = 0;
   out_9159347319026665498[77] = 0;
   out_9159347319026665498[78] = 0;
   out_9159347319026665498[79] = 0;
   out_9159347319026665498[80] = 1.0;
}
void f_fun(double *state, double dt, double *out_2361706241053013187) {
   out_2361706241053013187[0] = state[0];
   out_2361706241053013187[1] = state[1];
   out_2361706241053013187[2] = state[2];
   out_2361706241053013187[3] = state[3];
   out_2361706241053013187[4] = state[4];
   out_2361706241053013187[5] = dt*((-state[4] + (-center_to_front*stiffness_front*state[0] + center_to_rear*stiffness_rear*state[0])/(mass*state[4]))*state[6] - 9.8000000000000007*state[8] + stiffness_front*(-state[2] - state[3] + state[7])*state[0]/(mass*state[1]) + (-stiffness_front*state[0] - stiffness_rear*state[0])*state[5]/(mass*state[4])) + state[5];
   out_2361706241053013187[6] = dt*(center_to_front*stiffness_front*(-state[2] - state[3] + state[7])*state[0]/(rotational_inertia*state[1]) + (-center_to_front*stiffness_front*state[0] + center_to_rear*stiffness_rear*state[0])*state[5]/(rotational_inertia*state[4]) + (-pow(center_to_front, 2)*stiffness_front*state[0] - pow(center_to_rear, 2)*stiffness_rear*state[0])*state[6]/(rotational_inertia*state[4])) + state[6];
   out_2361706241053013187[7] = state[7];
   out_2361706241053013187[8] = state[8];
}
void F_fun(double *state, double dt, double *out_7833708970991022757) {
   out_7833708970991022757[0] = 1;
   out_7833708970991022757[1] = 0;
   out_7833708970991022757[2] = 0;
   out_7833708970991022757[3] = 0;
   out_7833708970991022757[4] = 0;
   out_7833708970991022757[5] = 0;
   out_7833708970991022757[6] = 0;
   out_7833708970991022757[7] = 0;
   out_7833708970991022757[8] = 0;
   out_7833708970991022757[9] = 0;
   out_7833708970991022757[10] = 1;
   out_7833708970991022757[11] = 0;
   out_7833708970991022757[12] = 0;
   out_7833708970991022757[13] = 0;
   out_7833708970991022757[14] = 0;
   out_7833708970991022757[15] = 0;
   out_7833708970991022757[16] = 0;
   out_7833708970991022757[17] = 0;
   out_7833708970991022757[18] = 0;
   out_7833708970991022757[19] = 0;
   out_7833708970991022757[20] = 1;
   out_7833708970991022757[21] = 0;
   out_7833708970991022757[22] = 0;
   out_7833708970991022757[23] = 0;
   out_7833708970991022757[24] = 0;
   out_7833708970991022757[25] = 0;
   out_7833708970991022757[26] = 0;
   out_7833708970991022757[27] = 0;
   out_7833708970991022757[28] = 0;
   out_7833708970991022757[29] = 0;
   out_7833708970991022757[30] = 1;
   out_7833708970991022757[31] = 0;
   out_7833708970991022757[32] = 0;
   out_7833708970991022757[33] = 0;
   out_7833708970991022757[34] = 0;
   out_7833708970991022757[35] = 0;
   out_7833708970991022757[36] = 0;
   out_7833708970991022757[37] = 0;
   out_7833708970991022757[38] = 0;
   out_7833708970991022757[39] = 0;
   out_7833708970991022757[40] = 1;
   out_7833708970991022757[41] = 0;
   out_7833708970991022757[42] = 0;
   out_7833708970991022757[43] = 0;
   out_7833708970991022757[44] = 0;
   out_7833708970991022757[45] = dt*(stiffness_front*(-state[2] - state[3] + state[7])/(mass*state[1]) + (-stiffness_front - stiffness_rear)*state[5]/(mass*state[4]) + (-center_to_front*stiffness_front + center_to_rear*stiffness_rear)*state[6]/(mass*state[4]));
   out_7833708970991022757[46] = -dt*stiffness_front*(-state[2] - state[3] + state[7])*state[0]/(mass*pow(state[1], 2));
   out_7833708970991022757[47] = -dt*stiffness_front*state[0]/(mass*state[1]);
   out_7833708970991022757[48] = -dt*stiffness_front*state[0]/(mass*state[1]);
   out_7833708970991022757[49] = dt*((-1 - (-center_to_front*stiffness_front*state[0] + center_to_rear*stiffness_rear*state[0])/(mass*pow(state[4], 2)))*state[6] - (-stiffness_front*state[0] - stiffness_rear*state[0])*state[5]/(mass*pow(state[4], 2)));
   out_7833708970991022757[50] = dt*(-stiffness_front*state[0] - stiffness_rear*state[0])/(mass*state[4]) + 1;
   out_7833708970991022757[51] = dt*(-state[4] + (-center_to_front*stiffness_front*state[0] + center_to_rear*stiffness_rear*state[0])/(mass*state[4]));
   out_7833708970991022757[52] = dt*stiffness_front*state[0]/(mass*state[1]);
   out_7833708970991022757[53] = -9.8000000000000007*dt;
   out_7833708970991022757[54] = dt*(center_to_front*stiffness_front*(-state[2] - state[3] + state[7])/(rotational_inertia*state[1]) + (-center_to_front*stiffness_front + center_to_rear*stiffness_rear)*state[5]/(rotational_inertia*state[4]) + (-pow(center_to_front, 2)*stiffness_front - pow(center_to_rear, 2)*stiffness_rear)*state[6]/(rotational_inertia*state[4]));
   out_7833708970991022757[55] = -center_to_front*dt*stiffness_front*(-state[2] - state[3] + state[7])*state[0]/(rotational_inertia*pow(state[1], 2));
   out_7833708970991022757[56] = -center_to_front*dt*stiffness_front*state[0]/(rotational_inertia*state[1]);
   out_7833708970991022757[57] = -center_to_front*dt*stiffness_front*state[0]/(rotational_inertia*state[1]);
   out_7833708970991022757[58] = dt*(-(-center_to_front*stiffness_front*state[0] + center_to_rear*stiffness_rear*state[0])*state[5]/(rotational_inertia*pow(state[4], 2)) - (-pow(center_to_front, 2)*stiffness_front*state[0] - pow(center_to_rear, 2)*stiffness_rear*state[0])*state[6]/(rotational_inertia*pow(state[4], 2)));
   out_7833708970991022757[59] = dt*(-center_to_front*stiffness_front*state[0] + center_to_rear*stiffness_rear*state[0])/(rotational_inertia*state[4]);
   out_7833708970991022757[60] = dt*(-pow(center_to_front, 2)*stiffness_front*state[0] - pow(center_to_rear, 2)*stiffness_rear*state[0])/(rotational_inertia*state[4]) + 1;
   out_7833708970991022757[61] = center_to_front*dt*stiffness_front*state[0]/(rotational_inertia*state[1]);
   out_7833708970991022757[62] = 0;
   out_7833708970991022757[63] = 0;
   out_7833708970991022757[64] = 0;
   out_7833708970991022757[65] = 0;
   out_7833708970991022757[66] = 0;
   out_7833708970991022757[67] = 0;
   out_7833708970991022757[68] = 0;
   out_7833708970991022757[69] = 0;
   out_7833708970991022757[70] = 1;
   out_7833708970991022757[71] = 0;
   out_7833708970991022757[72] = 0;
   out_7833708970991022757[73] = 0;
   out_7833708970991022757[74] = 0;
   out_7833708970991022757[75] = 0;
   out_7833708970991022757[76] = 0;
   out_7833708970991022757[77] = 0;
   out_7833708970991022757[78] = 0;
   out_7833708970991022757[79] = 0;
   out_7833708970991022757[80] = 1;
}
void h_25(double *state, double *unused, double *out_4071926554182390842) {
   out_4071926554182390842[0] = state[6];
}
void H_25(double *state, double *unused, double *out_9008868320898015614) {
   out_9008868320898015614[0] = 0;
   out_9008868320898015614[1] = 0;
   out_9008868320898015614[2] = 0;
   out_9008868320898015614[3] = 0;
   out_9008868320898015614[4] = 0;
   out_9008868320898015614[5] = 0;
   out_9008868320898015614[6] = 1;
   out_9008868320898015614[7] = 0;
   out_9008868320898015614[8] = 0;
}
void h_24(double *state, double *unused, double *out_5515076732582473760) {
   out_5515076732582473760[0] = state[4];
   out_5515076732582473760[1] = state[5];
}
void H_24(double *state, double *unused, double *out_2807835641046854188) {
   out_2807835641046854188[0] = 0;
   out_2807835641046854188[1] = 0;
   out_2807835641046854188[2] = 0;
   out_2807835641046854188[3] = 0;
   out_2807835641046854188[4] = 1;
   out_2807835641046854188[5] = 0;
   out_2807835641046854188[6] = 0;
   out_2807835641046854188[7] = 0;
   out_2807835641046854188[8] = 0;
   out_2807835641046854188[9] = 0;
   out_2807835641046854188[10] = 0;
   out_2807835641046854188[11] = 0;
   out_2807835641046854188[12] = 0;
   out_2807835641046854188[13] = 0;
   out_2807835641046854188[14] = 1;
   out_2807835641046854188[15] = 0;
   out_2807835641046854188[16] = 0;
   out_2807835641046854188[17] = 0;
}
void h_30(double *state, double *unused, double *out_4347120616466896731) {
   out_4347120616466896731[0] = state[4];
}
void H_30(double *state, double *unused, double *out_8879529373754775544) {
   out_8879529373754775544[0] = 0;
   out_8879529373754775544[1] = 0;
   out_8879529373754775544[2] = 0;
   out_8879529373754775544[3] = 0;
   out_8879529373754775544[4] = 1;
   out_8879529373754775544[5] = 0;
   out_8879529373754775544[6] = 0;
   out_8879529373754775544[7] = 0;
   out_8879529373754775544[8] = 0;
}
void h_26(double *state, double *unused, double *out_654552651193948914) {
   out_654552651193948914[0] = state[7];
}
void H_26(double *state, double *unused, double *out_5267365002023959390) {
   out_5267365002023959390[0] = 0;
   out_5267365002023959390[1] = 0;
   out_5267365002023959390[2] = 0;
   out_5267365002023959390[3] = 0;
   out_5267365002023959390[4] = 0;
   out_5267365002023959390[5] = 0;
   out_5267365002023959390[6] = 0;
   out_5267365002023959390[7] = 1;
   out_5267365002023959390[8] = 0;
}
void h_27(double *state, double *unused, double *out_2327114963231458304) {
   out_2327114963231458304[0] = state[3];
}
void H_27(double *state, double *unused, double *out_6704766061954350633) {
   out_6704766061954350633[0] = 0;
   out_6704766061954350633[1] = 0;
   out_6704766061954350633[2] = 0;
   out_6704766061954350633[3] = 1;
   out_6704766061954350633[4] = 0;
   out_6704766061954350633[5] = 0;
   out_6704766061954350633[6] = 0;
   out_6704766061954350633[7] = 0;
   out_6704766061954350633[8] = 0;
}
void h_29(double *state, double *unused, double *out_7622968429214353320) {
   out_7622968429214353320[0] = state[1];
}
void H_29(double *state, double *unused, double *out_9056983355640383888) {
   out_9056983355640383888[0] = 0;
   out_9056983355640383888[1] = 1;
   out_9056983355640383888[2] = 0;
   out_9056983355640383888[3] = 0;
   out_9056983355640383888[4] = 0;
   out_9056983355640383888[5] = 0;
   out_9056983355640383888[6] = 0;
   out_9056983355640383888[7] = 0;
   out_9056983355640383888[8] = 0;
}
void h_28(double *state, double *unused, double *out_5892882148671924724) {
   out_5892882148671924724[0] = state[0];
}
void H_28(double *state, double *unused, double *out_4307361700999637154) {
   out_4307361700999637154[0] = 1;
   out_4307361700999637154[1] = 0;
   out_4307361700999637154[2] = 0;
   out_4307361700999637154[3] = 0;
   out_4307361700999637154[4] = 0;
   out_4307361700999637154[5] = 0;
   out_4307361700999637154[6] = 0;
   out_4307361700999637154[7] = 0;
   out_4307361700999637154[8] = 0;
}
void h_31(double *state, double *unused, double *out_7171601562541174804) {
   out_7171601562541174804[0] = state[8];
}
void H_31(double *state, double *unused, double *out_9039514282774976042) {
   out_9039514282774976042[0] = 0;
   out_9039514282774976042[1] = 0;
   out_9039514282774976042[2] = 0;
   out_9039514282774976042[3] = 0;
   out_9039514282774976042[4] = 0;
   out_9039514282774976042[5] = 0;
   out_9039514282774976042[6] = 0;
   out_9039514282774976042[7] = 0;
   out_9039514282774976042[8] = 1;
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
void car_err_fun(double *nom_x, double *delta_x, double *out_3416132602155924476) {
  err_fun(nom_x, delta_x, out_3416132602155924476);
}
void car_inv_err_fun(double *nom_x, double *true_x, double *out_169964586276522230) {
  inv_err_fun(nom_x, true_x, out_169964586276522230);
}
void car_H_mod_fun(double *state, double *out_9159347319026665498) {
  H_mod_fun(state, out_9159347319026665498);
}
void car_f_fun(double *state, double dt, double *out_2361706241053013187) {
  f_fun(state,  dt, out_2361706241053013187);
}
void car_F_fun(double *state, double dt, double *out_7833708970991022757) {
  F_fun(state,  dt, out_7833708970991022757);
}
void car_h_25(double *state, double *unused, double *out_4071926554182390842) {
  h_25(state, unused, out_4071926554182390842);
}
void car_H_25(double *state, double *unused, double *out_9008868320898015614) {
  H_25(state, unused, out_9008868320898015614);
}
void car_h_24(double *state, double *unused, double *out_5515076732582473760) {
  h_24(state, unused, out_5515076732582473760);
}
void car_H_24(double *state, double *unused, double *out_2807835641046854188) {
  H_24(state, unused, out_2807835641046854188);
}
void car_h_30(double *state, double *unused, double *out_4347120616466896731) {
  h_30(state, unused, out_4347120616466896731);
}
void car_H_30(double *state, double *unused, double *out_8879529373754775544) {
  H_30(state, unused, out_8879529373754775544);
}
void car_h_26(double *state, double *unused, double *out_654552651193948914) {
  h_26(state, unused, out_654552651193948914);
}
void car_H_26(double *state, double *unused, double *out_5267365002023959390) {
  H_26(state, unused, out_5267365002023959390);
}
void car_h_27(double *state, double *unused, double *out_2327114963231458304) {
  h_27(state, unused, out_2327114963231458304);
}
void car_H_27(double *state, double *unused, double *out_6704766061954350633) {
  H_27(state, unused, out_6704766061954350633);
}
void car_h_29(double *state, double *unused, double *out_7622968429214353320) {
  h_29(state, unused, out_7622968429214353320);
}
void car_H_29(double *state, double *unused, double *out_9056983355640383888) {
  H_29(state, unused, out_9056983355640383888);
}
void car_h_28(double *state, double *unused, double *out_5892882148671924724) {
  h_28(state, unused, out_5892882148671924724);
}
void car_H_28(double *state, double *unused, double *out_4307361700999637154) {
  H_28(state, unused, out_4307361700999637154);
}
void car_h_31(double *state, double *unused, double *out_7171601562541174804) {
  h_31(state, unused, out_7171601562541174804);
}
void car_H_31(double *state, double *unused, double *out_9039514282774976042) {
  H_31(state, unused, out_9039514282774976042);
}
void car_predict(double *in_x, double *in_P, double *in_Q, double dt) {
  predict(in_x, in_P, in_Q, dt);
}
void car_set_mass(double x) {
  set_mass(x);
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
    { "mass", car_set_mass },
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
