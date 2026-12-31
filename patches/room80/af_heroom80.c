/* SPDX-License-Identifier: LGPL-2.1-or-later */
#include "libavutil/opt.h"
#include "libavutil/channel_layout.h"
#include "audio.h"
#include "avfilter.h"
#include "filters.h"
#include "formats.h"

void *he_room80_create(int rate, int early, int late);
void he_room80_free(void *state);
void he_room80_process(void *state, float *stereo, int count);

typedef struct Room80Context {
    const AVClass *class;
    int early, late;
    void *state;
} Room80Context;

static const AVOption heroom80_options[] = {
    { "early", "enable early reflections", offsetof(Room80Context, early), AV_OPT_TYPE_BOOL, {.i64=1}, 0, 1, AV_OPT_FLAG_AUDIO_PARAM|AV_OPT_FLAG_FILTERING_PARAM },
    { "late", "enable late reflections", offsetof(Room80Context, late), AV_OPT_TYPE_BOOL, {.i64=1}, 0, 1, AV_OPT_FLAG_AUDIO_PARAM|AV_OPT_FLAG_FILTERING_PARAM },
    { NULL },
};
AVFILTER_DEFINE_CLASS(heroom80);

static av_cold void uninit(AVFilterContext *ctx)
{
    Room80Context *s = ctx->priv;
    he_room80_free(s->state);
}

static int config_input(AVFilterLink *link)
{
    Room80Context *s = link->dst->priv;
    s->state = he_room80_create(link->sample_rate, s->early, s->late);
    return s->state ? 0 : AVERROR(ENOMEM);
}

static int query_formats(const AVFilterContext *ctx, AVFilterFormatsConfig **in, AVFilterFormatsConfig **out)
{
    static const enum AVSampleFormat formats[] = { AV_SAMPLE_FMT_FLT, AV_SAMPLE_FMT_NONE };
    static const AVChannelLayout stereo[] = { AV_CHANNEL_LAYOUT_STEREO, {0} };
    static const int rates[] = { 44100, 48000, -1 };
    int ret = ff_set_common_formats2(ctx, in, out, ff_make_format_list(formats));
    if (ret < 0)
        return ret;
    ret = ff_set_common_channel_layouts2(ctx, in, out, ff_make_channel_layout_list(stereo));
    if (ret < 0)
        return ret;
    return ff_set_common_samplerates2(ctx, in, out, ff_make_format_list(rates));
}

static int activate(AVFilterContext *ctx)
{
    Room80Context *s = ctx->priv;
    AVFilterLink *in = ctx->inputs[0], *out = ctx->outputs[0];
    AVFrame *frame;
    int ret;
    FF_FILTER_FORWARD_STATUS_BACK(out, in);
    ret = ff_inlink_consume_samples(in, 512, 512, &frame);
    if (ret < 0)
        return ret;
    if (ret > 0) {
        ret = av_frame_make_writable(frame);
        if (ret < 0) {
            av_frame_free(&frame);
            return ret;
        }
        he_room80_process(s->state, (float *)frame->data[0], frame->nb_samples);
        return ff_filter_frame(out, frame);
    }
    FF_FILTER_FORWARD_STATUS(in, out);
    FF_FILTER_FORWARD_WANTED(out, in);
    return FFERROR_NOT_READY;
}

static const AVFilterPad inputs[] = {
    { .name = "default", .type = AVMEDIA_TYPE_AUDIO, .config_props = config_input },
};

const FFFilter ff_af_heroom80 = {
    .p.name = "heroom80",
    .p.description = NULL_IF_CONFIG_SMALL("Isolated QQ 608 room experiment with Resonance Audio."),
    .p.priv_class = &heroom80_class,
    .priv_size = sizeof(Room80Context),
    FILTER_INPUTS(inputs),
    FILTER_OUTPUTS(ff_audio_default_filterpad),
    FILTER_QUERY_FUNC2(query_formats),
    .uninit = uninit,
    .activate = activate,
};
