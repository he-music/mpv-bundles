// SPDX-License-Identifier: GPL-3.0-or-later
#ifndef AVFILTER_HEMVERB_BRIDGE_H
#define AVFILTER_HEMVERB_BRIDGE_H

#ifdef __cplusplus
extern "C" {
#endif

void *he_mverb_create(int rate, const double *values);
void he_mverb_process(void *state, float *left, float *right, int count);
void he_mverb_destroy(void *state);

#ifdef __cplusplus
}
#endif
#endif
