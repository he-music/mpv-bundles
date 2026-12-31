// SPDX-License-Identifier: LGPL-2.1-or-later
/* Real-time stereo plate ambience for HE-Music. */
#include <math.h>
#include "libavutil/channel_layout.h"
#include "libavutil/opt.h"
#include "audio.h"
#include "avfilter.h"
#include "filters.h"

enum { PLATE_BUFFER_SIZE = 38040 };
typedef struct {
    float buffer[PLATE_BUFFER_SIZE];
    int cursor;
    float input_lp;
    float damping_a, damping_b;
    float tank_feedback;
    float dry, wet, decay, diffusion;
} Plate;

static void plate_init(Plate *s, int k)
{
    float level = .095f;
    for (int i = 0; i < k; i++)
        level *= 1.0182960033416748f;
    if (k == 127)
        level = .95f;
    s->decay = powf(level, .5f + 64.f * (1.f / 127.f));
    s->diffusion = fminf(.5f, fmaxf(.25f, s->decay + .15f));
    s->dry = k >= 40 ? .897f : (40 - k) * .103f / 28.f + .897f;
    s->wet = k >= 40 ? .273f : (k - 12) * .00975f;
}

static int wrap(int idx)
{
    return idx < 0 ? idx + PLATE_BUFFER_SIZE : idx >= PLATE_BUFFER_SIZE ? idx - PLATE_BUFFER_SIZE : idx;
}

static float tap(const Plate *s, int pos, int delay)
{
    return s->buffer[wrap(pos - delay)];
}

static float exchange(Plate *s, int pos, float x)
{
    const float delayed = s->buffer[pos];
    s->buffer[pos] = x;
    return delayed;
}

static void plate_process(Plate *s, float *l, float *r)
{
    /* Fixed sample offsets, including at rates other than 44.1 kHz. */
    const int arrival = wrap(s->cursor + 4411);
    const float delayed_input = exchange(s, arrival, *l + *r);
    s->input_lp = tap(s, arrival, 1) * .649890304f + s->input_lp * .350109667f;
    /* Successive endpoints of the four input diffusers and the two tanks. */
    const int positions[] = {
        wrap(arrival + 210),
        wrap(arrival + 368),
        wrap(arrival + 929),
        wrap(arrival + 1339),
        wrap(arrival + 2428),
        wrap(arrival + 9051),
        wrap(arrival + 11729),
        wrap(arrival + 17263),
        wrap(arrival + 18702),
        wrap(arrival + 24975),
        wrap(arrival + 28924),
        wrap(arrival + 33630),
    };

    const float ap1in = s->input_lp - delayed_input * .75f;
    const float ap1delay = exchange(s, positions[0], ap1in);
    const float ap2in = (delayed_input + ap1in * .75f) - ap1delay * .75f;
    const float ap2delay = exchange(s, positions[1], ap2in);
    const float ap3in = (ap1delay + ap2in * .75f) - ap2delay * .625f;
    const float ap3delay = exchange(s, positions[2], ap3in);
    const float ap4in = (ap2delay + ap3in * .625f) - ap3delay * .625f;
    exchange(s, positions[3], ap4in);
    const float diffused = ap3delay + ap4in * .625f;

    const float tank_a1 = tap(s, positions[4], 1000);
    const float tank_a_input = (diffused + s->decay * s->tank_feedback) + tank_a1 * .7f;
    const float damp_a_input = exchange(s, positions[4], tank_a_input);
    s->damping_a = .4082898497581482f * s->damping_a + damp_a_input * .5917101502418518f;
    const float a_diffusion_delayed = exchange(s, positions[5], tank_a1 - tank_a_input * .7f);
    const float a_diffusion_input = s->damping_a * s->decay - a_diffusion_delayed * s->diffusion;
    const float a_to_b = exchange(s, positions[6], a_diffusion_input);
    exchange(s, positions[7], a_diffusion_delayed + s->diffusion * a_diffusion_input);

    const float tank_b1 = tap(s, positions[8], 1350);
    const float tank_b_input = (diffused + tank_b1 * .7f) + a_to_b * s->decay;
    const float damp_b_input = exchange(s, positions[8], tank_b_input);
    s->damping_b = .4082898497581482f * s->damping_b + damp_b_input * .5917101502418518f;
    const float b_diffusion_delayed = exchange(s, positions[9], tank_b1 - tank_b_input * .7f);
    const float b_diffusion_input = s->damping_b * s->decay - b_diffusion_delayed * s->diffusion;
    s->tank_feedback = exchange(s, positions[10], b_diffusion_input);
    exchange(s, positions[11], b_diffusion_delayed + s->diffusion * b_diffusion_input);
    s->cursor = positions[11];

    /* Each output uses a different set of taps from both tanks. */
    const float wet_l = ((((-tap(s, positions[5], 2961) - tap(s, positions[6], 278))
                          - tap(s, positions[7], 1584)) + tap(s, positions[9], 447))
                        + tap(s, positions[9], 4422)) - tap(s, positions[10], 2846)
                        + tap(s,s->cursor,2970);
    const float wet_r = ((((tap(s, positions[5], 447) + tap(s, positions[5], 5396))
                           - tap(s, positions[6], 1826)) + tap(s, positions[7], 3975))
                         - tap(s, positions[9], 3138)) - tap(s, positions[10], 498)
                         - tap(s,s->cursor,179);
    *l = wet_l * .3f * s->wet + s->dry * *l;
    *r = wet_r * .3f * s->wet + s->dry * *r;
}

typedef struct {
    const AVClass *class;
    int intensity;
    Plate plate;
} HEQQAmbienceContext;

#define OFFSET(x) offsetof(HEQQAmbienceContext, x)
#define FLAGS (AV_OPT_FLAG_AUDIO_PARAM | AV_OPT_FLAG_FILTERING_PARAM)

static const AVOption heqqambience_options[] = {
    { "intensity", "Set the ambience level", OFFSET(intensity), AV_OPT_TYPE_INT,
      { .i64 = 0 }, 0, 127, FLAGS },
    { NULL }
};

AVFILTER_DEFINE_CLASS(heqqambience);

static av_cold int init(AVFilterContext *ctx)
{
    HEQQAmbienceContext *s = ctx->priv;
    plate_init(&s->plate, s->intensity);
    return 0;
}

static int filter_frame(AVFilterLink *inlink, AVFrame *frame)
{
    AVFilterContext *ctx = inlink->dst;
    HEQQAmbienceContext *s = ctx->priv;
    const AVChannelLayout stereo = AV_CHANNEL_LAYOUT_STEREO;

    if (s->intensity > 0 && s->intensity != 12 &&
        !av_channel_layout_compare(&frame->ch_layout, &stereo)) {
        float *pcm = (float *)frame->data[0];
        for (int i = 0; i < frame->nb_samples; i++, pcm += 2)
            plate_process(&s->plate, pcm, pcm + 1);
    }
    return ff_filter_frame(ctx->outputs[0], frame);
}

static const AVFilterPad inputs[] = {
    {
        .name         = "default",
        .type         = AVMEDIA_TYPE_AUDIO,
        .flags        = AVFILTERPAD_FLAG_NEEDS_WRITABLE,
        .filter_frame = filter_frame,
    },
};

const FFFilter ff_af_heqqambience = {
    .p.name        = "heqqambience",
    .p.description = NULL_IF_CONFIG_SMALL("HE-Music stereo plate ambience."),
    .p.priv_class  = &heqqambience_class,
    .priv_size     = sizeof(HEQQAmbienceContext),
    .init          = init,
    FILTER_INPUTS(inputs),
    FILTER_OUTPUTS(ff_audio_default_filterpad),
    FILTER_SINGLE_SAMPLEFMT(AV_SAMPLE_FMT_FLT),
};
