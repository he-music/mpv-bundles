// SPDX-License-Identifier: Apache-2.0
#include <memory>
#include <array>
#include "api/resonance_audio_api.h"
#include "platforms/common/room_effects_utils.h"

namespace {
constexpr unsigned kBlock = 512;
struct Room80 {
    std::unique_ptr<vraudio::ResonanceAudioApi> api;
    vraudio::ResonanceAudioApi::SourceId source;
};
}

extern "C" void* he_room80_create(int rate, int early, int late) noexcept {
    try {
        auto s = std::make_unique<Room80>();
        s->api.reset(vraudio::CreateResonanceAudioApi(2, kBlock, rate));
        if (!s->api) return nullptr;
        auto& audio = *s->api;
        s->source = audio.CreateSoundObjectSource(vraudio::RenderingMode::kRoomEffectsOnly);
        audio.SetSourcePosition(s->source, 0, 0, 0);
        audio.SetSourceRoomEffectsGain(s->source, 1);
        vraudio::RoomProperties room;
        room.dimensions[0] = 10;
        room.dimensions[1] = 5;
        room.dimensions[2] = 10;
        constexpr std::array<int, 6> materials{22, 22, 12, 1, 6, 6};
        for (unsigned i = 0; i < materials.size(); ++i)
            room.material_names[i] = static_cast<vraudio::MaterialName>(materials[i]);
        room.reflection_scalar = early ? 1.f : 0.f;
        room.reverb_gain = late ? 1.6f : 0.f;
        room.reverb_time = 1.28f;
        room.reverb_brightness = .6f;
        auto reflection = vraudio::ComputeReflectionProperties(room);
        reflection.cutoff_frequency = 4000;
        audio.SetReflectionProperties(reflection);
        audio.SetReverbProperties(vraudio::ComputeReverbProperties(room));
        audio.EnableRoomEffects(true);
        return s.release();
    } catch (...) {
        return nullptr;
    }
}

extern "C" void he_room80_free(void* state) noexcept {
    delete static_cast<Room80*>(state);
}

extern "C" void he_room80_process(void* state, float* stereo, int count) noexcept {
    auto& room = *static_cast<Room80*>(state);
    std::array<float,kBlock> mid{};
    std::array<float,2*kBlock> wet{};
    for (int i = 0; i < count; ++i)
        mid[i] = .5f * (stereo[i*2] + stereo[i*2+1]);
    room.api->SetInterleavedBuffer(room.source, mid.data(), 1, kBlock);
    if (room.api->FillInterleavedOutputBuffer(2, kBlock, wet.data()))
        for (int i = 0; i < 2*count; ++i) stereo[i] += 1.2f * wet[i];
}
