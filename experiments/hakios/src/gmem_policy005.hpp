// SPDX-License-Identifier: MIT
// Experimental CA pass gate; existing gmemPlan/gmemDrawOk still decide legality.
#pragma once
#include "hakios-metal/render.hpp"
#include "hakios-metal/texture.hpp"
namespace hackios005 {
inline bool candidate(const hakios::metal::RenderPass& p) {
    using namespace hakios::metal;
    if (!p.color0 || !p.more[0].texture || p.depth || p.stencil ||
        p.load != LoadAction::kLoad || p.store != StoreAction::kStore ||
        p.more[0].store != StoreAction::kDontCare ||
        (p.more[0].load != LoadAction::kDontCare && p.more[0].load != LoadAction::kLoad) ||
        p.level || p.slice || p.more[0].level || p.more[0].slice) return false;
    for (unsigned i = 1; i < kMaxColorOutputs - 1; ++i) if (p.more[i].texture) return false;
    const unsigned w = p.color0->width(), h = p.color0->height();
    if (!((w == 1600 && h == 2560) || (w == 2560 && h == 1600))) return false;
    for (const Texture* t : {p.color0, p.more[0].texture}) {
        if (t->width() != w || t->height() != h || t->format() != PixelFormat::kBGRA8Unorm ||
            t->samples() != 1 || t->levels() != 1 || t->type() != TextureType::k2D || t->compressed()) return false;
    }
    return true;
}
inline hakios::metal::render::Options options(const hakios::metal::RenderPass& pass, bool enabled) {
    hakios::metal::render::Options o;
    o.gmem = enabled && candidate(pass);
    return o;
}
}
