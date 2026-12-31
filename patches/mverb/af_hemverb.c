// SPDX-License-Identifier: GPL-3.0-or-later
#include "libavutil/opt.h"
#include "avfilter.h"
#include "audio.h"
#include "filters.h"
#include "formats.h"
#include "hemverb_bridge.h"

typedef struct {
    const AVClass *class;
    void *state;
    double damping, density, bandwidth, decay, predelay, size, gain, mix, early;
} HeMVerbContext;

#define FLAGS (AV_OPT_FLAG_AUDIO_PARAM | AV_OPT_FLAG_FILTERING_PARAM)
#define PARAM(name, field, value, maximum) { name, name, offsetof(HeMVerbContext, field), AV_OPT_TYPE_DOUBLE, {.dbl = value}, 0, maximum, FLAGS }
static const AVOption hemverb_options[] = {
    PARAM("damping", damping, 0.5, 1),
    PARAM("density", density, 0.5, 1),
    PARAM("bandwidth", bandwidth, 1, 1),
    PARAM("decay", decay, 0.5, 1),
    PARAM("predelay_ms", predelay, 0, 200),
    PARAM("size", size, 0.5, 1),
    PARAM("gain", gain, 1, 1),
    PARAM("mix", mix, 0.5, 1),
    PARAM("early_mix", early, 0.5, 1),
    { NULL },
};
AVFILTER_DEFINE_CLASS(hemverb);

static av_cold void uninit(AVFilterContext *ctx)
{
    HeMVerbContext *s = ctx->priv;
    he_mverb_destroy(s->state);
    s->state = NULL;
}

static int config_input(AVFilterLink *link)
{
    HeMVerbContext *s = link->dst->priv;
    const double params[] = {
        s->damping, s->density, s->bandwidth, s->decay, s->predelay / 200,
        s->size, s->gain, s->mix, s->early,
    };
    if (link->sample_rate < 8000 || link->sample_rate > 384000)
        return AVERROR(EINVAL);
    uninit(link->dst);
    s->state = he_mverb_create(link->sample_rate, params);
    return s->state ? 0 : AVERROR(ENOMEM);
}

static int activate(AVFilterContext *ctx)
{
    HeMVerbContext *s = ctx->priv;
    AVFilterLink *in = ctx->inputs[0], *out = ctx->outputs[0];
    AVFrame *frame = NULL;
    int ret;
    const int queued = ff_inlink_queued_samples(in);
    const int count = av_clip((queued / 128) * 128, 128, 4096);
    FF_FILTER_FORWARD_STATUS_BACK(out, in);
    ret = ff_inlink_consume_samples(in, count, count, &frame);
    if (ret < 0)
        return ret;
    if (ret > 0) {
        ret = av_frame_make_writable(frame);
        if (ret < 0) {
            av_frame_free(&frame);
            return ret;
        }
        float *pcm = (float *)frame->extended_data[0];
        float left[128], right[128];
        for (int n = 0; n < frame->nb_samples; n += 128) {
            const int frames = FFMIN(128, frame->nb_samples - n);
            for (int i = 0; i < frames; ++i) {
                left[i] = pcm[2*(n+i)];
                right[i] = pcm[2*(n+i)+1];
            }
            he_mverb_process(s->state, left, right, frames);
            for (int i = 0; i < frames; ++i) {
                pcm[2*(n+i)] = left[i];
                pcm[2*(n+i)+1] = right[i];
            }
        }
        return ff_filter_frame(out, frame);
    }
    FF_FILTER_FORWARD_STATUS(in, out);
    FF_FILTER_FORWARD_WANTED(out, in);
    return FFERROR_NOT_READY;
}

static const AVFilterPad inputs[] = {
    { .name = "default", .type = AVMEDIA_TYPE_AUDIO, .config_props = config_input },
};

static const AVChannelLayout layouts[] = { AV_CHANNEL_LAYOUT_STEREO, {0} };
static int query_formats(const AVFilterContext *ctx, AVFilterFormatsConfig **in, AVFilterFormatsConfig **out)
{
    static const enum AVSampleFormat formats[] = { AV_SAMPLE_FMT_FLT, AV_SAMPLE_FMT_NONE };
    int ret = ff_set_sample_formats_from_list2(ctx, in, out, formats);
    if (ret < 0)
        return ret;
    return ff_set_common_channel_layouts_from_list2(ctx, in, out, layouts) ?:
           ff_set_common_all_samplerates2(ctx, in, out);
}

const FFFilter ff_af_hemverb = {
    .p.name = "hemverb",
    .p.description = NULL_IF_CONFIG_SMALL("HE-Music MVerb reverb."),
    .p.priv_class = &hemverb_class,
    .priv_size = sizeof(HeMVerbContext),
    FILTER_INPUTS(inputs),
    FILTER_OUTPUTS(ff_audio_default_filterpad),
    FILTER_QUERY_FUNC2(query_formats),
    .uninit = uninit,
    .activate = activate,
};
