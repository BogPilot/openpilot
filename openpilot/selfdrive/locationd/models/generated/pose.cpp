#include "pose.h"

namespace {
#define DIM 18
#define EDIM 18
#define MEDIM 18
typedef void (*Hfun)(double *, double *, double *);
const static double MAHA_THRESH_4 = 7.814727903251177;
const static double MAHA_THRESH_10 = 7.814727903251177;
const static double MAHA_THRESH_13 = 7.814727903251177;
const static double MAHA_THRESH_14 = 7.814727903251177;

/******************************************************************************
 *                      Code generated with SymPy 1.14.0                      *
 *                                                                            *
 *              See http://www.sympy.org/ for more information.               *
 *                                                                            *
 *                         This file is part of 'ekf'                         *
 ******************************************************************************/
void err_fun(double *nom_x, double *delta_x, double *out_9067646029401836016) {
   out_9067646029401836016[0] = delta_x[0] + nom_x[0];
   out_9067646029401836016[1] = delta_x[1] + nom_x[1];
   out_9067646029401836016[2] = delta_x[2] + nom_x[2];
   out_9067646029401836016[3] = delta_x[3] + nom_x[3];
   out_9067646029401836016[4] = delta_x[4] + nom_x[4];
   out_9067646029401836016[5] = delta_x[5] + nom_x[5];
   out_9067646029401836016[6] = delta_x[6] + nom_x[6];
   out_9067646029401836016[7] = delta_x[7] + nom_x[7];
   out_9067646029401836016[8] = delta_x[8] + nom_x[8];
   out_9067646029401836016[9] = delta_x[9] + nom_x[9];
   out_9067646029401836016[10] = delta_x[10] + nom_x[10];
   out_9067646029401836016[11] = delta_x[11] + nom_x[11];
   out_9067646029401836016[12] = delta_x[12] + nom_x[12];
   out_9067646029401836016[13] = delta_x[13] + nom_x[13];
   out_9067646029401836016[14] = delta_x[14] + nom_x[14];
   out_9067646029401836016[15] = delta_x[15] + nom_x[15];
   out_9067646029401836016[16] = delta_x[16] + nom_x[16];
   out_9067646029401836016[17] = delta_x[17] + nom_x[17];
}
void inv_err_fun(double *nom_x, double *true_x, double *out_1392669592985936044) {
   out_1392669592985936044[0] = -nom_x[0] + true_x[0];
   out_1392669592985936044[1] = -nom_x[1] + true_x[1];
   out_1392669592985936044[2] = -nom_x[2] + true_x[2];
   out_1392669592985936044[3] = -nom_x[3] + true_x[3];
   out_1392669592985936044[4] = -nom_x[4] + true_x[4];
   out_1392669592985936044[5] = -nom_x[5] + true_x[5];
   out_1392669592985936044[6] = -nom_x[6] + true_x[6];
   out_1392669592985936044[7] = -nom_x[7] + true_x[7];
   out_1392669592985936044[8] = -nom_x[8] + true_x[8];
   out_1392669592985936044[9] = -nom_x[9] + true_x[9];
   out_1392669592985936044[10] = -nom_x[10] + true_x[10];
   out_1392669592985936044[11] = -nom_x[11] + true_x[11];
   out_1392669592985936044[12] = -nom_x[12] + true_x[12];
   out_1392669592985936044[13] = -nom_x[13] + true_x[13];
   out_1392669592985936044[14] = -nom_x[14] + true_x[14];
   out_1392669592985936044[15] = -nom_x[15] + true_x[15];
   out_1392669592985936044[16] = -nom_x[16] + true_x[16];
   out_1392669592985936044[17] = -nom_x[17] + true_x[17];
}
void H_mod_fun(double *state, double *out_9158927630358945228) {
   out_9158927630358945228[0] = 1.0;
   out_9158927630358945228[1] = 0.0;
   out_9158927630358945228[2] = 0.0;
   out_9158927630358945228[3] = 0.0;
   out_9158927630358945228[4] = 0.0;
   out_9158927630358945228[5] = 0.0;
   out_9158927630358945228[6] = 0.0;
   out_9158927630358945228[7] = 0.0;
   out_9158927630358945228[8] = 0.0;
   out_9158927630358945228[9] = 0.0;
   out_9158927630358945228[10] = 0.0;
   out_9158927630358945228[11] = 0.0;
   out_9158927630358945228[12] = 0.0;
   out_9158927630358945228[13] = 0.0;
   out_9158927630358945228[14] = 0.0;
   out_9158927630358945228[15] = 0.0;
   out_9158927630358945228[16] = 0.0;
   out_9158927630358945228[17] = 0.0;
   out_9158927630358945228[18] = 0.0;
   out_9158927630358945228[19] = 1.0;
   out_9158927630358945228[20] = 0.0;
   out_9158927630358945228[21] = 0.0;
   out_9158927630358945228[22] = 0.0;
   out_9158927630358945228[23] = 0.0;
   out_9158927630358945228[24] = 0.0;
   out_9158927630358945228[25] = 0.0;
   out_9158927630358945228[26] = 0.0;
   out_9158927630358945228[27] = 0.0;
   out_9158927630358945228[28] = 0.0;
   out_9158927630358945228[29] = 0.0;
   out_9158927630358945228[30] = 0.0;
   out_9158927630358945228[31] = 0.0;
   out_9158927630358945228[32] = 0.0;
   out_9158927630358945228[33] = 0.0;
   out_9158927630358945228[34] = 0.0;
   out_9158927630358945228[35] = 0.0;
   out_9158927630358945228[36] = 0.0;
   out_9158927630358945228[37] = 0.0;
   out_9158927630358945228[38] = 1.0;
   out_9158927630358945228[39] = 0.0;
   out_9158927630358945228[40] = 0.0;
   out_9158927630358945228[41] = 0.0;
   out_9158927630358945228[42] = 0.0;
   out_9158927630358945228[43] = 0.0;
   out_9158927630358945228[44] = 0.0;
   out_9158927630358945228[45] = 0.0;
   out_9158927630358945228[46] = 0.0;
   out_9158927630358945228[47] = 0.0;
   out_9158927630358945228[48] = 0.0;
   out_9158927630358945228[49] = 0.0;
   out_9158927630358945228[50] = 0.0;
   out_9158927630358945228[51] = 0.0;
   out_9158927630358945228[52] = 0.0;
   out_9158927630358945228[53] = 0.0;
   out_9158927630358945228[54] = 0.0;
   out_9158927630358945228[55] = 0.0;
   out_9158927630358945228[56] = 0.0;
   out_9158927630358945228[57] = 1.0;
   out_9158927630358945228[58] = 0.0;
   out_9158927630358945228[59] = 0.0;
   out_9158927630358945228[60] = 0.0;
   out_9158927630358945228[61] = 0.0;
   out_9158927630358945228[62] = 0.0;
   out_9158927630358945228[63] = 0.0;
   out_9158927630358945228[64] = 0.0;
   out_9158927630358945228[65] = 0.0;
   out_9158927630358945228[66] = 0.0;
   out_9158927630358945228[67] = 0.0;
   out_9158927630358945228[68] = 0.0;
   out_9158927630358945228[69] = 0.0;
   out_9158927630358945228[70] = 0.0;
   out_9158927630358945228[71] = 0.0;
   out_9158927630358945228[72] = 0.0;
   out_9158927630358945228[73] = 0.0;
   out_9158927630358945228[74] = 0.0;
   out_9158927630358945228[75] = 0.0;
   out_9158927630358945228[76] = 1.0;
   out_9158927630358945228[77] = 0.0;
   out_9158927630358945228[78] = 0.0;
   out_9158927630358945228[79] = 0.0;
   out_9158927630358945228[80] = 0.0;
   out_9158927630358945228[81] = 0.0;
   out_9158927630358945228[82] = 0.0;
   out_9158927630358945228[83] = 0.0;
   out_9158927630358945228[84] = 0.0;
   out_9158927630358945228[85] = 0.0;
   out_9158927630358945228[86] = 0.0;
   out_9158927630358945228[87] = 0.0;
   out_9158927630358945228[88] = 0.0;
   out_9158927630358945228[89] = 0.0;
   out_9158927630358945228[90] = 0.0;
   out_9158927630358945228[91] = 0.0;
   out_9158927630358945228[92] = 0.0;
   out_9158927630358945228[93] = 0.0;
   out_9158927630358945228[94] = 0.0;
   out_9158927630358945228[95] = 1.0;
   out_9158927630358945228[96] = 0.0;
   out_9158927630358945228[97] = 0.0;
   out_9158927630358945228[98] = 0.0;
   out_9158927630358945228[99] = 0.0;
   out_9158927630358945228[100] = 0.0;
   out_9158927630358945228[101] = 0.0;
   out_9158927630358945228[102] = 0.0;
   out_9158927630358945228[103] = 0.0;
   out_9158927630358945228[104] = 0.0;
   out_9158927630358945228[105] = 0.0;
   out_9158927630358945228[106] = 0.0;
   out_9158927630358945228[107] = 0.0;
   out_9158927630358945228[108] = 0.0;
   out_9158927630358945228[109] = 0.0;
   out_9158927630358945228[110] = 0.0;
   out_9158927630358945228[111] = 0.0;
   out_9158927630358945228[112] = 0.0;
   out_9158927630358945228[113] = 0.0;
   out_9158927630358945228[114] = 1.0;
   out_9158927630358945228[115] = 0.0;
   out_9158927630358945228[116] = 0.0;
   out_9158927630358945228[117] = 0.0;
   out_9158927630358945228[118] = 0.0;
   out_9158927630358945228[119] = 0.0;
   out_9158927630358945228[120] = 0.0;
   out_9158927630358945228[121] = 0.0;
   out_9158927630358945228[122] = 0.0;
   out_9158927630358945228[123] = 0.0;
   out_9158927630358945228[124] = 0.0;
   out_9158927630358945228[125] = 0.0;
   out_9158927630358945228[126] = 0.0;
   out_9158927630358945228[127] = 0.0;
   out_9158927630358945228[128] = 0.0;
   out_9158927630358945228[129] = 0.0;
   out_9158927630358945228[130] = 0.0;
   out_9158927630358945228[131] = 0.0;
   out_9158927630358945228[132] = 0.0;
   out_9158927630358945228[133] = 1.0;
   out_9158927630358945228[134] = 0.0;
   out_9158927630358945228[135] = 0.0;
   out_9158927630358945228[136] = 0.0;
   out_9158927630358945228[137] = 0.0;
   out_9158927630358945228[138] = 0.0;
   out_9158927630358945228[139] = 0.0;
   out_9158927630358945228[140] = 0.0;
   out_9158927630358945228[141] = 0.0;
   out_9158927630358945228[142] = 0.0;
   out_9158927630358945228[143] = 0.0;
   out_9158927630358945228[144] = 0.0;
   out_9158927630358945228[145] = 0.0;
   out_9158927630358945228[146] = 0.0;
   out_9158927630358945228[147] = 0.0;
   out_9158927630358945228[148] = 0.0;
   out_9158927630358945228[149] = 0.0;
   out_9158927630358945228[150] = 0.0;
   out_9158927630358945228[151] = 0.0;
   out_9158927630358945228[152] = 1.0;
   out_9158927630358945228[153] = 0.0;
   out_9158927630358945228[154] = 0.0;
   out_9158927630358945228[155] = 0.0;
   out_9158927630358945228[156] = 0.0;
   out_9158927630358945228[157] = 0.0;
   out_9158927630358945228[158] = 0.0;
   out_9158927630358945228[159] = 0.0;
   out_9158927630358945228[160] = 0.0;
   out_9158927630358945228[161] = 0.0;
   out_9158927630358945228[162] = 0.0;
   out_9158927630358945228[163] = 0.0;
   out_9158927630358945228[164] = 0.0;
   out_9158927630358945228[165] = 0.0;
   out_9158927630358945228[166] = 0.0;
   out_9158927630358945228[167] = 0.0;
   out_9158927630358945228[168] = 0.0;
   out_9158927630358945228[169] = 0.0;
   out_9158927630358945228[170] = 0.0;
   out_9158927630358945228[171] = 1.0;
   out_9158927630358945228[172] = 0.0;
   out_9158927630358945228[173] = 0.0;
   out_9158927630358945228[174] = 0.0;
   out_9158927630358945228[175] = 0.0;
   out_9158927630358945228[176] = 0.0;
   out_9158927630358945228[177] = 0.0;
   out_9158927630358945228[178] = 0.0;
   out_9158927630358945228[179] = 0.0;
   out_9158927630358945228[180] = 0.0;
   out_9158927630358945228[181] = 0.0;
   out_9158927630358945228[182] = 0.0;
   out_9158927630358945228[183] = 0.0;
   out_9158927630358945228[184] = 0.0;
   out_9158927630358945228[185] = 0.0;
   out_9158927630358945228[186] = 0.0;
   out_9158927630358945228[187] = 0.0;
   out_9158927630358945228[188] = 0.0;
   out_9158927630358945228[189] = 0.0;
   out_9158927630358945228[190] = 1.0;
   out_9158927630358945228[191] = 0.0;
   out_9158927630358945228[192] = 0.0;
   out_9158927630358945228[193] = 0.0;
   out_9158927630358945228[194] = 0.0;
   out_9158927630358945228[195] = 0.0;
   out_9158927630358945228[196] = 0.0;
   out_9158927630358945228[197] = 0.0;
   out_9158927630358945228[198] = 0.0;
   out_9158927630358945228[199] = 0.0;
   out_9158927630358945228[200] = 0.0;
   out_9158927630358945228[201] = 0.0;
   out_9158927630358945228[202] = 0.0;
   out_9158927630358945228[203] = 0.0;
   out_9158927630358945228[204] = 0.0;
   out_9158927630358945228[205] = 0.0;
   out_9158927630358945228[206] = 0.0;
   out_9158927630358945228[207] = 0.0;
   out_9158927630358945228[208] = 0.0;
   out_9158927630358945228[209] = 1.0;
   out_9158927630358945228[210] = 0.0;
   out_9158927630358945228[211] = 0.0;
   out_9158927630358945228[212] = 0.0;
   out_9158927630358945228[213] = 0.0;
   out_9158927630358945228[214] = 0.0;
   out_9158927630358945228[215] = 0.0;
   out_9158927630358945228[216] = 0.0;
   out_9158927630358945228[217] = 0.0;
   out_9158927630358945228[218] = 0.0;
   out_9158927630358945228[219] = 0.0;
   out_9158927630358945228[220] = 0.0;
   out_9158927630358945228[221] = 0.0;
   out_9158927630358945228[222] = 0.0;
   out_9158927630358945228[223] = 0.0;
   out_9158927630358945228[224] = 0.0;
   out_9158927630358945228[225] = 0.0;
   out_9158927630358945228[226] = 0.0;
   out_9158927630358945228[227] = 0.0;
   out_9158927630358945228[228] = 1.0;
   out_9158927630358945228[229] = 0.0;
   out_9158927630358945228[230] = 0.0;
   out_9158927630358945228[231] = 0.0;
   out_9158927630358945228[232] = 0.0;
   out_9158927630358945228[233] = 0.0;
   out_9158927630358945228[234] = 0.0;
   out_9158927630358945228[235] = 0.0;
   out_9158927630358945228[236] = 0.0;
   out_9158927630358945228[237] = 0.0;
   out_9158927630358945228[238] = 0.0;
   out_9158927630358945228[239] = 0.0;
   out_9158927630358945228[240] = 0.0;
   out_9158927630358945228[241] = 0.0;
   out_9158927630358945228[242] = 0.0;
   out_9158927630358945228[243] = 0.0;
   out_9158927630358945228[244] = 0.0;
   out_9158927630358945228[245] = 0.0;
   out_9158927630358945228[246] = 0.0;
   out_9158927630358945228[247] = 1.0;
   out_9158927630358945228[248] = 0.0;
   out_9158927630358945228[249] = 0.0;
   out_9158927630358945228[250] = 0.0;
   out_9158927630358945228[251] = 0.0;
   out_9158927630358945228[252] = 0.0;
   out_9158927630358945228[253] = 0.0;
   out_9158927630358945228[254] = 0.0;
   out_9158927630358945228[255] = 0.0;
   out_9158927630358945228[256] = 0.0;
   out_9158927630358945228[257] = 0.0;
   out_9158927630358945228[258] = 0.0;
   out_9158927630358945228[259] = 0.0;
   out_9158927630358945228[260] = 0.0;
   out_9158927630358945228[261] = 0.0;
   out_9158927630358945228[262] = 0.0;
   out_9158927630358945228[263] = 0.0;
   out_9158927630358945228[264] = 0.0;
   out_9158927630358945228[265] = 0.0;
   out_9158927630358945228[266] = 1.0;
   out_9158927630358945228[267] = 0.0;
   out_9158927630358945228[268] = 0.0;
   out_9158927630358945228[269] = 0.0;
   out_9158927630358945228[270] = 0.0;
   out_9158927630358945228[271] = 0.0;
   out_9158927630358945228[272] = 0.0;
   out_9158927630358945228[273] = 0.0;
   out_9158927630358945228[274] = 0.0;
   out_9158927630358945228[275] = 0.0;
   out_9158927630358945228[276] = 0.0;
   out_9158927630358945228[277] = 0.0;
   out_9158927630358945228[278] = 0.0;
   out_9158927630358945228[279] = 0.0;
   out_9158927630358945228[280] = 0.0;
   out_9158927630358945228[281] = 0.0;
   out_9158927630358945228[282] = 0.0;
   out_9158927630358945228[283] = 0.0;
   out_9158927630358945228[284] = 0.0;
   out_9158927630358945228[285] = 1.0;
   out_9158927630358945228[286] = 0.0;
   out_9158927630358945228[287] = 0.0;
   out_9158927630358945228[288] = 0.0;
   out_9158927630358945228[289] = 0.0;
   out_9158927630358945228[290] = 0.0;
   out_9158927630358945228[291] = 0.0;
   out_9158927630358945228[292] = 0.0;
   out_9158927630358945228[293] = 0.0;
   out_9158927630358945228[294] = 0.0;
   out_9158927630358945228[295] = 0.0;
   out_9158927630358945228[296] = 0.0;
   out_9158927630358945228[297] = 0.0;
   out_9158927630358945228[298] = 0.0;
   out_9158927630358945228[299] = 0.0;
   out_9158927630358945228[300] = 0.0;
   out_9158927630358945228[301] = 0.0;
   out_9158927630358945228[302] = 0.0;
   out_9158927630358945228[303] = 0.0;
   out_9158927630358945228[304] = 1.0;
   out_9158927630358945228[305] = 0.0;
   out_9158927630358945228[306] = 0.0;
   out_9158927630358945228[307] = 0.0;
   out_9158927630358945228[308] = 0.0;
   out_9158927630358945228[309] = 0.0;
   out_9158927630358945228[310] = 0.0;
   out_9158927630358945228[311] = 0.0;
   out_9158927630358945228[312] = 0.0;
   out_9158927630358945228[313] = 0.0;
   out_9158927630358945228[314] = 0.0;
   out_9158927630358945228[315] = 0.0;
   out_9158927630358945228[316] = 0.0;
   out_9158927630358945228[317] = 0.0;
   out_9158927630358945228[318] = 0.0;
   out_9158927630358945228[319] = 0.0;
   out_9158927630358945228[320] = 0.0;
   out_9158927630358945228[321] = 0.0;
   out_9158927630358945228[322] = 0.0;
   out_9158927630358945228[323] = 1.0;
}
void f_fun(double *state, double dt, double *out_3519700007097509606) {
   out_3519700007097509606[0] = atan2((sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) - (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) + sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), -(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]));
   out_3519700007097509606[1] = asin(sin(dt*state[7])*cos(state[0])*cos(state[1]) - sin(dt*state[8])*sin(state[0])*cos(dt*state[7])*cos(state[1]) + sin(state[1])*cos(dt*state[7])*cos(dt*state[8]));
   out_3519700007097509606[2] = atan2(-(-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) + sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]), -(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]));
   out_3519700007097509606[3] = dt*state[12] + state[3];
   out_3519700007097509606[4] = dt*state[13] + state[4];
   out_3519700007097509606[5] = dt*state[14] + state[5];
   out_3519700007097509606[6] = state[6];
   out_3519700007097509606[7] = state[7];
   out_3519700007097509606[8] = state[8];
   out_3519700007097509606[9] = state[9];
   out_3519700007097509606[10] = state[10];
   out_3519700007097509606[11] = state[11];
   out_3519700007097509606[12] = state[12];
   out_3519700007097509606[13] = state[13];
   out_3519700007097509606[14] = state[14];
   out_3519700007097509606[15] = state[15];
   out_3519700007097509606[16] = state[16];
   out_3519700007097509606[17] = state[17];
}
void F_fun(double *state, double dt, double *out_3763704147639007398) {
   out_3763704147639007398[0] = ((-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*cos(state[0])*cos(state[1]) - sin(state[0])*cos(dt*state[6])*cos(dt*state[7])*cos(state[1]))*(-(sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) + (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) - sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]))/(pow(-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2) + pow((sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) - (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) + sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2)) + ((sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*cos(state[0])*cos(state[1]) - sin(dt*state[6])*sin(state[0])*cos(dt*state[7])*cos(state[1]))*(-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]))/(pow(-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2) + pow((sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) - (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) + sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2));
   out_3763704147639007398[1] = ((-sin(dt*state[6])*sin(dt*state[8]) - sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*cos(state[1]) - (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*sin(state[1]) - sin(state[1])*cos(dt*state[6])*cos(dt*state[7])*cos(state[0]))*(-(sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) + (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) - sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]))/(pow(-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2) + pow((sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) - (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) + sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2)) + (-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]))*(-(sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*sin(state[1]) + (-sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) + sin(dt*state[8])*cos(dt*state[6]))*cos(state[1]) - sin(dt*state[6])*sin(state[1])*cos(dt*state[7])*cos(state[0]))/(pow(-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2) + pow((sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) - (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) + sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2));
   out_3763704147639007398[2] = 0;
   out_3763704147639007398[3] = 0;
   out_3763704147639007398[4] = 0;
   out_3763704147639007398[5] = 0;
   out_3763704147639007398[6] = (-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]))*(dt*cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]) + (-dt*sin(dt*state[6])*sin(dt*state[8]) - dt*sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-dt*sin(dt*state[6])*cos(dt*state[8]) + dt*sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]))/(pow(-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2) + pow((sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) - (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) + sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2)) + (-(sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) + (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) - sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]))*(-dt*sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]) + (-dt*sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) - dt*cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) + (dt*sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - dt*sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]))/(pow(-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2) + pow((sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) - (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) + sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2));
   out_3763704147639007398[7] = (-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]))*(-dt*sin(dt*state[6])*sin(dt*state[7])*cos(state[0])*cos(state[1]) + dt*sin(dt*state[6])*sin(dt*state[8])*sin(state[0])*cos(dt*state[7])*cos(state[1]) - dt*sin(dt*state[6])*sin(state[1])*cos(dt*state[7])*cos(dt*state[8]))/(pow(-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2) + pow((sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) - (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) + sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2)) + (-(sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) + (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) - sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]))*(-dt*sin(dt*state[7])*cos(dt*state[6])*cos(state[0])*cos(state[1]) + dt*sin(dt*state[8])*sin(state[0])*cos(dt*state[6])*cos(dt*state[7])*cos(state[1]) - dt*sin(state[1])*cos(dt*state[6])*cos(dt*state[7])*cos(dt*state[8]))/(pow(-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2) + pow((sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) - (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) + sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2));
   out_3763704147639007398[8] = ((dt*sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + dt*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (dt*sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - dt*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]))*(-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]))/(pow(-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2) + pow((sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) - (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) + sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2)) + ((dt*sin(dt*state[6])*sin(dt*state[8]) + dt*sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) + (-dt*sin(dt*state[6])*cos(dt*state[8]) + dt*sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]))*(-(sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) + (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) - sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]))/(pow(-(sin(dt*state[6])*sin(dt*state[8]) + sin(dt*state[7])*cos(dt*state[6])*cos(dt*state[8]))*sin(state[1]) + (-sin(dt*state[6])*cos(dt*state[8]) + sin(dt*state[7])*sin(dt*state[8])*cos(dt*state[6]))*sin(state[0])*cos(state[1]) + cos(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2) + pow((sin(dt*state[6])*sin(dt*state[7])*sin(dt*state[8]) + cos(dt*state[6])*cos(dt*state[8]))*sin(state[0])*cos(state[1]) - (sin(dt*state[6])*sin(dt*state[7])*cos(dt*state[8]) - sin(dt*state[8])*cos(dt*state[6]))*sin(state[1]) + sin(dt*state[6])*cos(dt*state[7])*cos(state[0])*cos(state[1]), 2));
   out_3763704147639007398[9] = 0;
   out_3763704147639007398[10] = 0;
   out_3763704147639007398[11] = 0;
   out_3763704147639007398[12] = 0;
   out_3763704147639007398[13] = 0;
   out_3763704147639007398[14] = 0;
   out_3763704147639007398[15] = 0;
   out_3763704147639007398[16] = 0;
   out_3763704147639007398[17] = 0;
   out_3763704147639007398[18] = (-sin(dt*state[7])*sin(state[0])*cos(state[1]) - sin(dt*state[8])*cos(dt*state[7])*cos(state[0])*cos(state[1]))/sqrt(1 - pow(sin(dt*state[7])*cos(state[0])*cos(state[1]) - sin(dt*state[8])*sin(state[0])*cos(dt*state[7])*cos(state[1]) + sin(state[1])*cos(dt*state[7])*cos(dt*state[8]), 2));
   out_3763704147639007398[19] = (-sin(dt*state[7])*sin(state[1])*cos(state[0]) + sin(dt*state[8])*sin(state[0])*sin(state[1])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1]))/sqrt(1 - pow(sin(dt*state[7])*cos(state[0])*cos(state[1]) - sin(dt*state[8])*sin(state[0])*cos(dt*state[7])*cos(state[1]) + sin(state[1])*cos(dt*state[7])*cos(dt*state[8]), 2));
   out_3763704147639007398[20] = 0;
   out_3763704147639007398[21] = 0;
   out_3763704147639007398[22] = 0;
   out_3763704147639007398[23] = 0;
   out_3763704147639007398[24] = 0;
   out_3763704147639007398[25] = (dt*sin(dt*state[7])*sin(dt*state[8])*sin(state[0])*cos(state[1]) - dt*sin(dt*state[7])*sin(state[1])*cos(dt*state[8]) + dt*cos(dt*state[7])*cos(state[0])*cos(state[1]))/sqrt(1 - pow(sin(dt*state[7])*cos(state[0])*cos(state[1]) - sin(dt*state[8])*sin(state[0])*cos(dt*state[7])*cos(state[1]) + sin(state[1])*cos(dt*state[7])*cos(dt*state[8]), 2));
   out_3763704147639007398[26] = (-dt*sin(dt*state[8])*sin(state[1])*cos(dt*state[7]) - dt*sin(state[0])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]))/sqrt(1 - pow(sin(dt*state[7])*cos(state[0])*cos(state[1]) - sin(dt*state[8])*sin(state[0])*cos(dt*state[7])*cos(state[1]) + sin(state[1])*cos(dt*state[7])*cos(dt*state[8]), 2));
   out_3763704147639007398[27] = 0;
   out_3763704147639007398[28] = 0;
   out_3763704147639007398[29] = 0;
   out_3763704147639007398[30] = 0;
   out_3763704147639007398[31] = 0;
   out_3763704147639007398[32] = 0;
   out_3763704147639007398[33] = 0;
   out_3763704147639007398[34] = 0;
   out_3763704147639007398[35] = 0;
   out_3763704147639007398[36] = ((sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[7]))*((-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) - (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) - sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]))/(pow(-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]), 2) + pow(-(-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) + sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]), 2)) + ((-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[7]))*(-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]))/(pow(-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]), 2) + pow(-(-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) + sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]), 2));
   out_3763704147639007398[37] = (-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]))*(-sin(dt*state[7])*sin(state[2])*cos(state[0])*cos(state[1]) + sin(dt*state[8])*sin(state[0])*sin(state[2])*cos(dt*state[7])*cos(state[1]) - sin(state[1])*sin(state[2])*cos(dt*state[7])*cos(dt*state[8]))/(pow(-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]), 2) + pow(-(-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) + sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]), 2)) + ((-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) - (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) - sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]))*(-sin(dt*state[7])*cos(state[0])*cos(state[1])*cos(state[2]) + sin(dt*state[8])*sin(state[0])*cos(dt*state[7])*cos(state[1])*cos(state[2]) - sin(state[1])*cos(dt*state[7])*cos(dt*state[8])*cos(state[2]))/(pow(-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]), 2) + pow(-(-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) + sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]), 2));
   out_3763704147639007398[38] = ((-sin(state[0])*sin(state[2]) - sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]))*(-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]))/(pow(-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]), 2) + pow(-(-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) + sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]), 2)) + ((-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) + (-sin(state[0])*sin(state[1])*sin(state[2]) - cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) - sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]))*((-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) - (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) - sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]))/(pow(-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]), 2) + pow(-(-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) + sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]), 2));
   out_3763704147639007398[39] = 0;
   out_3763704147639007398[40] = 0;
   out_3763704147639007398[41] = 0;
   out_3763704147639007398[42] = 0;
   out_3763704147639007398[43] = (-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]))*(dt*(sin(state[0])*cos(state[2]) - sin(state[1])*sin(state[2])*cos(state[0]))*cos(dt*state[7]) - dt*(sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[7])*sin(dt*state[8]) - dt*sin(dt*state[7])*sin(state[2])*cos(dt*state[8])*cos(state[1]))/(pow(-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]), 2) + pow(-(-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) + sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]), 2)) + ((-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) - (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) - sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]))*(dt*(-sin(state[0])*sin(state[2]) - sin(state[1])*cos(state[0])*cos(state[2]))*cos(dt*state[7]) - dt*(sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[7])*sin(dt*state[8]) - dt*sin(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]))/(pow(-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]), 2) + pow(-(-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) + sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]), 2));
   out_3763704147639007398[44] = (dt*(sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*cos(dt*state[7])*cos(dt*state[8]) - dt*sin(dt*state[8])*sin(state[2])*cos(dt*state[7])*cos(state[1]))*(-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]))/(pow(-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]), 2) + pow(-(-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) + sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]), 2)) + (dt*(sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*cos(dt*state[7])*cos(dt*state[8]) - dt*sin(dt*state[8])*cos(dt*state[7])*cos(state[1])*cos(state[2]))*((-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) - (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) - sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]))/(pow(-(sin(state[0])*sin(state[2]) + sin(state[1])*cos(state[0])*cos(state[2]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*cos(state[2]) - sin(state[2])*cos(state[0]))*sin(dt*state[8])*cos(dt*state[7]) + cos(dt*state[7])*cos(dt*state[8])*cos(state[1])*cos(state[2]), 2) + pow(-(-sin(state[0])*cos(state[2]) + sin(state[1])*sin(state[2])*cos(state[0]))*sin(dt*state[7]) + (sin(state[0])*sin(state[1])*sin(state[2]) + cos(state[0])*cos(state[2]))*sin(dt*state[8])*cos(dt*state[7]) + sin(state[2])*cos(dt*state[7])*cos(dt*state[8])*cos(state[1]), 2));
   out_3763704147639007398[45] = 0;
   out_3763704147639007398[46] = 0;
   out_3763704147639007398[47] = 0;
   out_3763704147639007398[48] = 0;
   out_3763704147639007398[49] = 0;
   out_3763704147639007398[50] = 0;
   out_3763704147639007398[51] = 0;
   out_3763704147639007398[52] = 0;
   out_3763704147639007398[53] = 0;
   out_3763704147639007398[54] = 0;
   out_3763704147639007398[55] = 0;
   out_3763704147639007398[56] = 0;
   out_3763704147639007398[57] = 1;
   out_3763704147639007398[58] = 0;
   out_3763704147639007398[59] = 0;
   out_3763704147639007398[60] = 0;
   out_3763704147639007398[61] = 0;
   out_3763704147639007398[62] = 0;
   out_3763704147639007398[63] = 0;
   out_3763704147639007398[64] = 0;
   out_3763704147639007398[65] = 0;
   out_3763704147639007398[66] = dt;
   out_3763704147639007398[67] = 0;
   out_3763704147639007398[68] = 0;
   out_3763704147639007398[69] = 0;
   out_3763704147639007398[70] = 0;
   out_3763704147639007398[71] = 0;
   out_3763704147639007398[72] = 0;
   out_3763704147639007398[73] = 0;
   out_3763704147639007398[74] = 0;
   out_3763704147639007398[75] = 0;
   out_3763704147639007398[76] = 1;
   out_3763704147639007398[77] = 0;
   out_3763704147639007398[78] = 0;
   out_3763704147639007398[79] = 0;
   out_3763704147639007398[80] = 0;
   out_3763704147639007398[81] = 0;
   out_3763704147639007398[82] = 0;
   out_3763704147639007398[83] = 0;
   out_3763704147639007398[84] = 0;
   out_3763704147639007398[85] = dt;
   out_3763704147639007398[86] = 0;
   out_3763704147639007398[87] = 0;
   out_3763704147639007398[88] = 0;
   out_3763704147639007398[89] = 0;
   out_3763704147639007398[90] = 0;
   out_3763704147639007398[91] = 0;
   out_3763704147639007398[92] = 0;
   out_3763704147639007398[93] = 0;
   out_3763704147639007398[94] = 0;
   out_3763704147639007398[95] = 1;
   out_3763704147639007398[96] = 0;
   out_3763704147639007398[97] = 0;
   out_3763704147639007398[98] = 0;
   out_3763704147639007398[99] = 0;
   out_3763704147639007398[100] = 0;
   out_3763704147639007398[101] = 0;
   out_3763704147639007398[102] = 0;
   out_3763704147639007398[103] = 0;
   out_3763704147639007398[104] = dt;
   out_3763704147639007398[105] = 0;
   out_3763704147639007398[106] = 0;
   out_3763704147639007398[107] = 0;
   out_3763704147639007398[108] = 0;
   out_3763704147639007398[109] = 0;
   out_3763704147639007398[110] = 0;
   out_3763704147639007398[111] = 0;
   out_3763704147639007398[112] = 0;
   out_3763704147639007398[113] = 0;
   out_3763704147639007398[114] = 1;
   out_3763704147639007398[115] = 0;
   out_3763704147639007398[116] = 0;
   out_3763704147639007398[117] = 0;
   out_3763704147639007398[118] = 0;
   out_3763704147639007398[119] = 0;
   out_3763704147639007398[120] = 0;
   out_3763704147639007398[121] = 0;
   out_3763704147639007398[122] = 0;
   out_3763704147639007398[123] = 0;
   out_3763704147639007398[124] = 0;
   out_3763704147639007398[125] = 0;
   out_3763704147639007398[126] = 0;
   out_3763704147639007398[127] = 0;
   out_3763704147639007398[128] = 0;
   out_3763704147639007398[129] = 0;
   out_3763704147639007398[130] = 0;
   out_3763704147639007398[131] = 0;
   out_3763704147639007398[132] = 0;
   out_3763704147639007398[133] = 1;
   out_3763704147639007398[134] = 0;
   out_3763704147639007398[135] = 0;
   out_3763704147639007398[136] = 0;
   out_3763704147639007398[137] = 0;
   out_3763704147639007398[138] = 0;
   out_3763704147639007398[139] = 0;
   out_3763704147639007398[140] = 0;
   out_3763704147639007398[141] = 0;
   out_3763704147639007398[142] = 0;
   out_3763704147639007398[143] = 0;
   out_3763704147639007398[144] = 0;
   out_3763704147639007398[145] = 0;
   out_3763704147639007398[146] = 0;
   out_3763704147639007398[147] = 0;
   out_3763704147639007398[148] = 0;
   out_3763704147639007398[149] = 0;
   out_3763704147639007398[150] = 0;
   out_3763704147639007398[151] = 0;
   out_3763704147639007398[152] = 1;
   out_3763704147639007398[153] = 0;
   out_3763704147639007398[154] = 0;
   out_3763704147639007398[155] = 0;
   out_3763704147639007398[156] = 0;
   out_3763704147639007398[157] = 0;
   out_3763704147639007398[158] = 0;
   out_3763704147639007398[159] = 0;
   out_3763704147639007398[160] = 0;
   out_3763704147639007398[161] = 0;
   out_3763704147639007398[162] = 0;
   out_3763704147639007398[163] = 0;
   out_3763704147639007398[164] = 0;
   out_3763704147639007398[165] = 0;
   out_3763704147639007398[166] = 0;
   out_3763704147639007398[167] = 0;
   out_3763704147639007398[168] = 0;
   out_3763704147639007398[169] = 0;
   out_3763704147639007398[170] = 0;
   out_3763704147639007398[171] = 1;
   out_3763704147639007398[172] = 0;
   out_3763704147639007398[173] = 0;
   out_3763704147639007398[174] = 0;
   out_3763704147639007398[175] = 0;
   out_3763704147639007398[176] = 0;
   out_3763704147639007398[177] = 0;
   out_3763704147639007398[178] = 0;
   out_3763704147639007398[179] = 0;
   out_3763704147639007398[180] = 0;
   out_3763704147639007398[181] = 0;
   out_3763704147639007398[182] = 0;
   out_3763704147639007398[183] = 0;
   out_3763704147639007398[184] = 0;
   out_3763704147639007398[185] = 0;
   out_3763704147639007398[186] = 0;
   out_3763704147639007398[187] = 0;
   out_3763704147639007398[188] = 0;
   out_3763704147639007398[189] = 0;
   out_3763704147639007398[190] = 1;
   out_3763704147639007398[191] = 0;
   out_3763704147639007398[192] = 0;
   out_3763704147639007398[193] = 0;
   out_3763704147639007398[194] = 0;
   out_3763704147639007398[195] = 0;
   out_3763704147639007398[196] = 0;
   out_3763704147639007398[197] = 0;
   out_3763704147639007398[198] = 0;
   out_3763704147639007398[199] = 0;
   out_3763704147639007398[200] = 0;
   out_3763704147639007398[201] = 0;
   out_3763704147639007398[202] = 0;
   out_3763704147639007398[203] = 0;
   out_3763704147639007398[204] = 0;
   out_3763704147639007398[205] = 0;
   out_3763704147639007398[206] = 0;
   out_3763704147639007398[207] = 0;
   out_3763704147639007398[208] = 0;
   out_3763704147639007398[209] = 1;
   out_3763704147639007398[210] = 0;
   out_3763704147639007398[211] = 0;
   out_3763704147639007398[212] = 0;
   out_3763704147639007398[213] = 0;
   out_3763704147639007398[214] = 0;
   out_3763704147639007398[215] = 0;
   out_3763704147639007398[216] = 0;
   out_3763704147639007398[217] = 0;
   out_3763704147639007398[218] = 0;
   out_3763704147639007398[219] = 0;
   out_3763704147639007398[220] = 0;
   out_3763704147639007398[221] = 0;
   out_3763704147639007398[222] = 0;
   out_3763704147639007398[223] = 0;
   out_3763704147639007398[224] = 0;
   out_3763704147639007398[225] = 0;
   out_3763704147639007398[226] = 0;
   out_3763704147639007398[227] = 0;
   out_3763704147639007398[228] = 1;
   out_3763704147639007398[229] = 0;
   out_3763704147639007398[230] = 0;
   out_3763704147639007398[231] = 0;
   out_3763704147639007398[232] = 0;
   out_3763704147639007398[233] = 0;
   out_3763704147639007398[234] = 0;
   out_3763704147639007398[235] = 0;
   out_3763704147639007398[236] = 0;
   out_3763704147639007398[237] = 0;
   out_3763704147639007398[238] = 0;
   out_3763704147639007398[239] = 0;
   out_3763704147639007398[240] = 0;
   out_3763704147639007398[241] = 0;
   out_3763704147639007398[242] = 0;
   out_3763704147639007398[243] = 0;
   out_3763704147639007398[244] = 0;
   out_3763704147639007398[245] = 0;
   out_3763704147639007398[246] = 0;
   out_3763704147639007398[247] = 1;
   out_3763704147639007398[248] = 0;
   out_3763704147639007398[249] = 0;
   out_3763704147639007398[250] = 0;
   out_3763704147639007398[251] = 0;
   out_3763704147639007398[252] = 0;
   out_3763704147639007398[253] = 0;
   out_3763704147639007398[254] = 0;
   out_3763704147639007398[255] = 0;
   out_3763704147639007398[256] = 0;
   out_3763704147639007398[257] = 0;
   out_3763704147639007398[258] = 0;
   out_3763704147639007398[259] = 0;
   out_3763704147639007398[260] = 0;
   out_3763704147639007398[261] = 0;
   out_3763704147639007398[262] = 0;
   out_3763704147639007398[263] = 0;
   out_3763704147639007398[264] = 0;
   out_3763704147639007398[265] = 0;
   out_3763704147639007398[266] = 1;
   out_3763704147639007398[267] = 0;
   out_3763704147639007398[268] = 0;
   out_3763704147639007398[269] = 0;
   out_3763704147639007398[270] = 0;
   out_3763704147639007398[271] = 0;
   out_3763704147639007398[272] = 0;
   out_3763704147639007398[273] = 0;
   out_3763704147639007398[274] = 0;
   out_3763704147639007398[275] = 0;
   out_3763704147639007398[276] = 0;
   out_3763704147639007398[277] = 0;
   out_3763704147639007398[278] = 0;
   out_3763704147639007398[279] = 0;
   out_3763704147639007398[280] = 0;
   out_3763704147639007398[281] = 0;
   out_3763704147639007398[282] = 0;
   out_3763704147639007398[283] = 0;
   out_3763704147639007398[284] = 0;
   out_3763704147639007398[285] = 1;
   out_3763704147639007398[286] = 0;
   out_3763704147639007398[287] = 0;
   out_3763704147639007398[288] = 0;
   out_3763704147639007398[289] = 0;
   out_3763704147639007398[290] = 0;
   out_3763704147639007398[291] = 0;
   out_3763704147639007398[292] = 0;
   out_3763704147639007398[293] = 0;
   out_3763704147639007398[294] = 0;
   out_3763704147639007398[295] = 0;
   out_3763704147639007398[296] = 0;
   out_3763704147639007398[297] = 0;
   out_3763704147639007398[298] = 0;
   out_3763704147639007398[299] = 0;
   out_3763704147639007398[300] = 0;
   out_3763704147639007398[301] = 0;
   out_3763704147639007398[302] = 0;
   out_3763704147639007398[303] = 0;
   out_3763704147639007398[304] = 1;
   out_3763704147639007398[305] = 0;
   out_3763704147639007398[306] = 0;
   out_3763704147639007398[307] = 0;
   out_3763704147639007398[308] = 0;
   out_3763704147639007398[309] = 0;
   out_3763704147639007398[310] = 0;
   out_3763704147639007398[311] = 0;
   out_3763704147639007398[312] = 0;
   out_3763704147639007398[313] = 0;
   out_3763704147639007398[314] = 0;
   out_3763704147639007398[315] = 0;
   out_3763704147639007398[316] = 0;
   out_3763704147639007398[317] = 0;
   out_3763704147639007398[318] = 0;
   out_3763704147639007398[319] = 0;
   out_3763704147639007398[320] = 0;
   out_3763704147639007398[321] = 0;
   out_3763704147639007398[322] = 0;
   out_3763704147639007398[323] = 1;
}
void h_4(double *state, double *unused, double *out_8050058994030739068) {
   out_8050058994030739068[0] = state[6] + state[9];
   out_8050058994030739068[1] = state[7] + state[10];
   out_8050058994030739068[2] = state[8] + state[11];
}
void H_4(double *state, double *unused, double *out_5387120420515037656) {
   out_5387120420515037656[0] = 0;
   out_5387120420515037656[1] = 0;
   out_5387120420515037656[2] = 0;
   out_5387120420515037656[3] = 0;
   out_5387120420515037656[4] = 0;
   out_5387120420515037656[5] = 0;
   out_5387120420515037656[6] = 1;
   out_5387120420515037656[7] = 0;
   out_5387120420515037656[8] = 0;
   out_5387120420515037656[9] = 1;
   out_5387120420515037656[10] = 0;
   out_5387120420515037656[11] = 0;
   out_5387120420515037656[12] = 0;
   out_5387120420515037656[13] = 0;
   out_5387120420515037656[14] = 0;
   out_5387120420515037656[15] = 0;
   out_5387120420515037656[16] = 0;
   out_5387120420515037656[17] = 0;
   out_5387120420515037656[18] = 0;
   out_5387120420515037656[19] = 0;
   out_5387120420515037656[20] = 0;
   out_5387120420515037656[21] = 0;
   out_5387120420515037656[22] = 0;
   out_5387120420515037656[23] = 0;
   out_5387120420515037656[24] = 0;
   out_5387120420515037656[25] = 1;
   out_5387120420515037656[26] = 0;
   out_5387120420515037656[27] = 0;
   out_5387120420515037656[28] = 1;
   out_5387120420515037656[29] = 0;
   out_5387120420515037656[30] = 0;
   out_5387120420515037656[31] = 0;
   out_5387120420515037656[32] = 0;
   out_5387120420515037656[33] = 0;
   out_5387120420515037656[34] = 0;
   out_5387120420515037656[35] = 0;
   out_5387120420515037656[36] = 0;
   out_5387120420515037656[37] = 0;
   out_5387120420515037656[38] = 0;
   out_5387120420515037656[39] = 0;
   out_5387120420515037656[40] = 0;
   out_5387120420515037656[41] = 0;
   out_5387120420515037656[42] = 0;
   out_5387120420515037656[43] = 0;
   out_5387120420515037656[44] = 1;
   out_5387120420515037656[45] = 0;
   out_5387120420515037656[46] = 0;
   out_5387120420515037656[47] = 1;
   out_5387120420515037656[48] = 0;
   out_5387120420515037656[49] = 0;
   out_5387120420515037656[50] = 0;
   out_5387120420515037656[51] = 0;
   out_5387120420515037656[52] = 0;
   out_5387120420515037656[53] = 0;
}
void h_10(double *state, double *unused, double *out_2530964797725671517) {
   out_2530964797725671517[0] = 9.8100000000000005*sin(state[1]) - state[4]*state[8] + state[5]*state[7] + state[12] + state[15];
   out_2530964797725671517[1] = -9.8100000000000005*sin(state[0])*cos(state[1]) + state[3]*state[8] - state[5]*state[6] + state[13] + state[16];
   out_2530964797725671517[2] = -9.8100000000000005*cos(state[0])*cos(state[1]) - state[3]*state[7] + state[4]*state[6] + state[14] + state[17];
}
void H_10(double *state, double *unused, double *out_2402982658986477364) {
   out_2402982658986477364[0] = 0;
   out_2402982658986477364[1] = 9.8100000000000005*cos(state[1]);
   out_2402982658986477364[2] = 0;
   out_2402982658986477364[3] = 0;
   out_2402982658986477364[4] = -state[8];
   out_2402982658986477364[5] = state[7];
   out_2402982658986477364[6] = 0;
   out_2402982658986477364[7] = state[5];
   out_2402982658986477364[8] = -state[4];
   out_2402982658986477364[9] = 0;
   out_2402982658986477364[10] = 0;
   out_2402982658986477364[11] = 0;
   out_2402982658986477364[12] = 1;
   out_2402982658986477364[13] = 0;
   out_2402982658986477364[14] = 0;
   out_2402982658986477364[15] = 1;
   out_2402982658986477364[16] = 0;
   out_2402982658986477364[17] = 0;
   out_2402982658986477364[18] = -9.8100000000000005*cos(state[0])*cos(state[1]);
   out_2402982658986477364[19] = 9.8100000000000005*sin(state[0])*sin(state[1]);
   out_2402982658986477364[20] = 0;
   out_2402982658986477364[21] = state[8];
   out_2402982658986477364[22] = 0;
   out_2402982658986477364[23] = -state[6];
   out_2402982658986477364[24] = -state[5];
   out_2402982658986477364[25] = 0;
   out_2402982658986477364[26] = state[3];
   out_2402982658986477364[27] = 0;
   out_2402982658986477364[28] = 0;
   out_2402982658986477364[29] = 0;
   out_2402982658986477364[30] = 0;
   out_2402982658986477364[31] = 1;
   out_2402982658986477364[32] = 0;
   out_2402982658986477364[33] = 0;
   out_2402982658986477364[34] = 1;
   out_2402982658986477364[35] = 0;
   out_2402982658986477364[36] = 9.8100000000000005*sin(state[0])*cos(state[1]);
   out_2402982658986477364[37] = 9.8100000000000005*sin(state[1])*cos(state[0]);
   out_2402982658986477364[38] = 0;
   out_2402982658986477364[39] = -state[7];
   out_2402982658986477364[40] = state[6];
   out_2402982658986477364[41] = 0;
   out_2402982658986477364[42] = state[4];
   out_2402982658986477364[43] = -state[3];
   out_2402982658986477364[44] = 0;
   out_2402982658986477364[45] = 0;
   out_2402982658986477364[46] = 0;
   out_2402982658986477364[47] = 0;
   out_2402982658986477364[48] = 0;
   out_2402982658986477364[49] = 0;
   out_2402982658986477364[50] = 1;
   out_2402982658986477364[51] = 0;
   out_2402982658986477364[52] = 0;
   out_2402982658986477364[53] = 1;
}
void h_13(double *state, double *unused, double *out_3835643617190704653) {
   out_3835643617190704653[0] = state[3];
   out_3835643617190704653[1] = state[4];
   out_3835643617190704653[2] = state[5];
}
void H_13(double *state, double *unused, double *out_2174846595182704855) {
   out_2174846595182704855[0] = 0;
   out_2174846595182704855[1] = 0;
   out_2174846595182704855[2] = 0;
   out_2174846595182704855[3] = 1;
   out_2174846595182704855[4] = 0;
   out_2174846595182704855[5] = 0;
   out_2174846595182704855[6] = 0;
   out_2174846595182704855[7] = 0;
   out_2174846595182704855[8] = 0;
   out_2174846595182704855[9] = 0;
   out_2174846595182704855[10] = 0;
   out_2174846595182704855[11] = 0;
   out_2174846595182704855[12] = 0;
   out_2174846595182704855[13] = 0;
   out_2174846595182704855[14] = 0;
   out_2174846595182704855[15] = 0;
   out_2174846595182704855[16] = 0;
   out_2174846595182704855[17] = 0;
   out_2174846595182704855[18] = 0;
   out_2174846595182704855[19] = 0;
   out_2174846595182704855[20] = 0;
   out_2174846595182704855[21] = 0;
   out_2174846595182704855[22] = 1;
   out_2174846595182704855[23] = 0;
   out_2174846595182704855[24] = 0;
   out_2174846595182704855[25] = 0;
   out_2174846595182704855[26] = 0;
   out_2174846595182704855[27] = 0;
   out_2174846595182704855[28] = 0;
   out_2174846595182704855[29] = 0;
   out_2174846595182704855[30] = 0;
   out_2174846595182704855[31] = 0;
   out_2174846595182704855[32] = 0;
   out_2174846595182704855[33] = 0;
   out_2174846595182704855[34] = 0;
   out_2174846595182704855[35] = 0;
   out_2174846595182704855[36] = 0;
   out_2174846595182704855[37] = 0;
   out_2174846595182704855[38] = 0;
   out_2174846595182704855[39] = 0;
   out_2174846595182704855[40] = 0;
   out_2174846595182704855[41] = 1;
   out_2174846595182704855[42] = 0;
   out_2174846595182704855[43] = 0;
   out_2174846595182704855[44] = 0;
   out_2174846595182704855[45] = 0;
   out_2174846595182704855[46] = 0;
   out_2174846595182704855[47] = 0;
   out_2174846595182704855[48] = 0;
   out_2174846595182704855[49] = 0;
   out_2174846595182704855[50] = 0;
   out_2174846595182704855[51] = 0;
   out_2174846595182704855[52] = 0;
   out_2174846595182704855[53] = 0;
}
void h_14(double *state, double *unused, double *out_4985911582953356678) {
   out_4985911582953356678[0] = state[6];
   out_4985911582953356678[1] = state[7];
   out_4985911582953356678[2] = state[8];
}
void H_14(double *state, double *unused, double *out_1423879564175553127) {
   out_1423879564175553127[0] = 0;
   out_1423879564175553127[1] = 0;
   out_1423879564175553127[2] = 0;
   out_1423879564175553127[3] = 0;
   out_1423879564175553127[4] = 0;
   out_1423879564175553127[5] = 0;
   out_1423879564175553127[6] = 1;
   out_1423879564175553127[7] = 0;
   out_1423879564175553127[8] = 0;
   out_1423879564175553127[9] = 0;
   out_1423879564175553127[10] = 0;
   out_1423879564175553127[11] = 0;
   out_1423879564175553127[12] = 0;
   out_1423879564175553127[13] = 0;
   out_1423879564175553127[14] = 0;
   out_1423879564175553127[15] = 0;
   out_1423879564175553127[16] = 0;
   out_1423879564175553127[17] = 0;
   out_1423879564175553127[18] = 0;
   out_1423879564175553127[19] = 0;
   out_1423879564175553127[20] = 0;
   out_1423879564175553127[21] = 0;
   out_1423879564175553127[22] = 0;
   out_1423879564175553127[23] = 0;
   out_1423879564175553127[24] = 0;
   out_1423879564175553127[25] = 1;
   out_1423879564175553127[26] = 0;
   out_1423879564175553127[27] = 0;
   out_1423879564175553127[28] = 0;
   out_1423879564175553127[29] = 0;
   out_1423879564175553127[30] = 0;
   out_1423879564175553127[31] = 0;
   out_1423879564175553127[32] = 0;
   out_1423879564175553127[33] = 0;
   out_1423879564175553127[34] = 0;
   out_1423879564175553127[35] = 0;
   out_1423879564175553127[36] = 0;
   out_1423879564175553127[37] = 0;
   out_1423879564175553127[38] = 0;
   out_1423879564175553127[39] = 0;
   out_1423879564175553127[40] = 0;
   out_1423879564175553127[41] = 0;
   out_1423879564175553127[42] = 0;
   out_1423879564175553127[43] = 0;
   out_1423879564175553127[44] = 1;
   out_1423879564175553127[45] = 0;
   out_1423879564175553127[46] = 0;
   out_1423879564175553127[47] = 0;
   out_1423879564175553127[48] = 0;
   out_1423879564175553127[49] = 0;
   out_1423879564175553127[50] = 0;
   out_1423879564175553127[51] = 0;
   out_1423879564175553127[52] = 0;
   out_1423879564175553127[53] = 0;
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

void pose_update_4(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea) {
  update<3, 3, 0>(in_x, in_P, h_4, H_4, NULL, in_z, in_R, in_ea, MAHA_THRESH_4);
}
void pose_update_10(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea) {
  update<3, 3, 0>(in_x, in_P, h_10, H_10, NULL, in_z, in_R, in_ea, MAHA_THRESH_10);
}
void pose_update_13(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea) {
  update<3, 3, 0>(in_x, in_P, h_13, H_13, NULL, in_z, in_R, in_ea, MAHA_THRESH_13);
}
void pose_update_14(double *in_x, double *in_P, double *in_z, double *in_R, double *in_ea) {
  update<3, 3, 0>(in_x, in_P, h_14, H_14, NULL, in_z, in_R, in_ea, MAHA_THRESH_14);
}
void pose_err_fun(double *nom_x, double *delta_x, double *out_9067646029401836016) {
  err_fun(nom_x, delta_x, out_9067646029401836016);
}
void pose_inv_err_fun(double *nom_x, double *true_x, double *out_1392669592985936044) {
  inv_err_fun(nom_x, true_x, out_1392669592985936044);
}
void pose_H_mod_fun(double *state, double *out_9158927630358945228) {
  H_mod_fun(state, out_9158927630358945228);
}
void pose_f_fun(double *state, double dt, double *out_3519700007097509606) {
  f_fun(state,  dt, out_3519700007097509606);
}
void pose_F_fun(double *state, double dt, double *out_3763704147639007398) {
  F_fun(state,  dt, out_3763704147639007398);
}
void pose_h_4(double *state, double *unused, double *out_8050058994030739068) {
  h_4(state, unused, out_8050058994030739068);
}
void pose_H_4(double *state, double *unused, double *out_5387120420515037656) {
  H_4(state, unused, out_5387120420515037656);
}
void pose_h_10(double *state, double *unused, double *out_2530964797725671517) {
  h_10(state, unused, out_2530964797725671517);
}
void pose_H_10(double *state, double *unused, double *out_2402982658986477364) {
  H_10(state, unused, out_2402982658986477364);
}
void pose_h_13(double *state, double *unused, double *out_3835643617190704653) {
  h_13(state, unused, out_3835643617190704653);
}
void pose_H_13(double *state, double *unused, double *out_2174846595182704855) {
  H_13(state, unused, out_2174846595182704855);
}
void pose_h_14(double *state, double *unused, double *out_4985911582953356678) {
  h_14(state, unused, out_4985911582953356678);
}
void pose_H_14(double *state, double *unused, double *out_1423879564175553127) {
  H_14(state, unused, out_1423879564175553127);
}
void pose_predict(double *in_x, double *in_P, double *in_Q, double dt) {
  predict(in_x, in_P, in_Q, dt);
}
}

const EKF pose = {
  .name = "pose",
  .kinds = { 4, 10, 13, 14 },
  .feature_kinds = {  },
  .f_fun = pose_f_fun,
  .F_fun = pose_F_fun,
  .err_fun = pose_err_fun,
  .inv_err_fun = pose_inv_err_fun,
  .H_mod_fun = pose_H_mod_fun,
  .predict = pose_predict,
  .hs = {
    { 4, pose_h_4 },
    { 10, pose_h_10 },
    { 13, pose_h_13 },
    { 14, pose_h_14 },
  },
  .Hs = {
    { 4, pose_H_4 },
    { 10, pose_H_10 },
    { 13, pose_H_13 },
    { 14, pose_H_14 },
  },
  .updates = {
    { 4, pose_update_4 },
    { 10, pose_update_10 },
    { 13, pose_update_13 },
    { 14, pose_update_14 },
  },
  .Hes = {
  },
  .sets = {
  },
  .extra_routines = {
  },
};

ekf_lib_init(pose)
