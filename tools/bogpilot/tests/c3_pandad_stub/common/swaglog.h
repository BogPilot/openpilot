#pragma once
// Host-test stand-in for common/swaglog.h: the log macros pandad's panda code uses, printed to stderr.
#include <cstdio>
#define LOGD(fmt, ...) std::fprintf(stderr, "D " fmt "\n", ## __VA_ARGS__)
#define LOGW(fmt, ...) std::fprintf(stderr, "W " fmt "\n", ## __VA_ARGS__)
#define LOGE(fmt, ...) std::fprintf(stderr, "E " fmt "\n", ## __VA_ARGS__)
#define LOGE_100(fmt, ...) std::fprintf(stderr, "E " fmt "\n", ## __VA_ARGS__)
#define LOGT(fmt, ...) do {} while (0)
