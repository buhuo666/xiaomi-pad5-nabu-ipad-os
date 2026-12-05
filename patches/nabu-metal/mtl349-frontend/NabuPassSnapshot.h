// SPDX-License-Identifier: MIT
// The native bridge and its optional attachment trace consume the same read of
// each Metal descriptor. Nothing is cached across encoders or used as a handle.
#pragma once
#include <cstdint>

namespace NabuPassSnapshot {
// Reader is a lightweight facade over the original Metal descriptor; test
// readers can supply the same contract without a GPU. Scalar enum fields remain
// observable to the Rust validation even for slots that bind no texture.
template<class Reader,class Wire,class Trace,class Texture>
inline void readCommon(const Reader &r,Wire &v,Trace &trace,Texture texture,Texture resolve,
                       bool traced,bool emptyColor) {
    v.load=r.load(); v.store=r.store(); v.store_action_options=r.options();
    // The runtime validates enum values first. Its color target builder then
    // emits None for a slot with neither a texture nor a resolve target. There
    // is no subresource or clear operation in that case. Depth/stencil and
    // resolve-only inputs deliberately retain their full original handling.
    if(!emptyColor) {
        v.level=r.level();v.slice=r.slice();v.depth_plane=r.depthPlane();
        v.resolve_level=r.resolveLevel();v.resolve_slice=r.resolveSlice();v.resolve_depth_plane=r.resolveDepthPlane();
    }
    if(traced) {
        trace.descriptor=r.identity();trace.texture=r.textureIdentity(texture);trace.resolveTexture=r.textureIdentity(resolve);
        if(texture || resolve) {
            trace.samples=r.samples(texture);trace.resolveSamples=r.samples(resolve);
            trace.level=v.level;trace.slice=v.slice;trace.depthPlane=v.depth_plane;
            trace.resolveLevel=v.resolve_level;trace.resolveSlice=v.resolve_slice;trace.resolveDepthPlane=v.resolve_depth_plane;
            trace.load=v.load;trace.store=v.store;trace.storeOptions=v.store_action_options;
        }
    }
}
template<class Wire,class GetClear> inline void readColorClear(Wire &out,bool bound,GetClear read) {
    if(bound) {
        const auto clear=read();
        out.clear[0]=clear.red;out.clear[1]=clear.green;out.clear[2]=clear.blue;out.clear[3]=clear.alpha;
    }
}
} // namespace NabuPassSnapshot
