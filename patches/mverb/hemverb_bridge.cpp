// SPDX-License-Identifier: GPL-3.0-or-later
// Wrapper for Martin Eastwood's MVerb (2010).
#include <algorithm>
#include <cmath>
#include <cstring>
#include <new>
#include "MVerb.h"
#include "hemverb_bridge.h"

extern "C" {
void *he_mverb_create(int rate, const double *values) {
    auto *engine = new (std::nothrow) MVerb<float>();
    if (!engine) return nullptr;
    engine->setSampleRate(rate);
    for (int i = 0; i < MVerb<float>::NUM_PARAMS; ++i)
        engine->setParameter(i, static_cast<float>(values[i]));
    return engine;
}
void he_mverb_process(void *state, float *left, float *right, int count) {
    float *samples[] = {left, right};
    static_cast<MVerb<float>*>(state)->process(samples, samples, count);
}
void he_mverb_destroy(void *state) {
    delete static_cast<MVerb<float>*>(state);
}
}
