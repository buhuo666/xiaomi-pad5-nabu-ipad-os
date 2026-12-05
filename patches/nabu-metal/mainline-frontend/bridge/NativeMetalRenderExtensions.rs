// SPDX-License-Identifier: MIT
// Included inside NativeMetalObjects, preserving its handle and error ownership.
use metal2vulkan::metal::DepthClipMode;
use metal2vulkan_runtime::{StoreActionOptions, VertexAmplificationViewMapping};

fn render_slice<'a, T>(pointer: *const T, count: usize) -> Result<&'a [T], String> {
    if count == 0 { return Ok(&[]); }
    if pointer.is_null() || count > (isize::MAX as usize) / std::mem::size_of::<T>() {
        return Err("invalid render array".into());
    }
    // The C ABI supplies count readable, aligned elements for this call only.
    Ok(unsafe { std::slice::from_raw_parts(pointer, count) })
}

fn render_index(index: u64) -> Result<u32, String> {
    u32::try_from(index).map_err(|_| "render binding index exceeds u32".into())
}

fn render_binding_first(first: u64, count: usize) -> Result<u32, String> {
    // An empty runtime binding range ignores its start, before range validation.
    if count == 0 { Ok(0) } else { render_index(first) }
}

fn render_clamps<'a>(minimums: *const f32, maximums: *const f32, count: usize)
    -> Result<Option<(&'a [f32], &'a [f32])>, String> {
    if minimums.is_null() && maximums.is_null() { return Ok(None); }
    Ok(Some((render_slice(minimums, count)?, render_slice(maximums, count)?)))
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_set_depth_clip(encoder: *mut NmbEncoder, mode: u64) -> bool {
    guard(false, || {
        render(encoder)?.set_depth_clip_mode(raw::<DepthClipMode>(mode, "depth clip mode")?)
            .map_err(e("depth clip mode"))?;
        Ok(true)
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_set_viewports(encoder: *mut NmbEncoder, values: *const f64, count: usize) -> bool {
    guard(false, || {
        let length = count.checked_mul(6).ok_or("viewport count overflow")?;
        let values = render_slice(values, length)?;
        let viewports: Vec<_> = values.chunks_exact(6)
            .map(|v| Viewport::new(v[0], v[1], v[2], v[3], v[4], v[5])).collect();
        render(encoder)?.set_viewports(&viewports).map_err(e("viewports"))?;
        Ok(true)
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_set_scissors(encoder: *mut NmbEncoder, values: *const u64, count: usize) -> bool {
    guard(false, || {
        let length = count.checked_mul(4).ok_or("scissor count overflow")?;
        let values = render_slice(values, length)?;
        let rects: Vec<_> = values.chunks_exact(4).map(|v| ScissorRect::new(v[0], v[1], v[2], v[3])).collect();
        render(encoder)?.set_scissor_rects(&rects).map_err(e("scissor rects"))?;
        Ok(true)
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_set_buffers(encoder: *mut NmbEncoder, stage: u32,
    handles: *const *mut NmbBuffer, offsets: *const u64, count: usize, first: u64) -> bool {
    guard(false, || {
        let buffers = render_slice(handles, count)?.iter()
            .map(|h| optional(*h).map(|b| b.map(|b| &b.0))).collect::<Result<Vec<_>, _>>()?;
        let offsets = render_slice(offsets, count)?;
        let first = render_binding_first(first, count)?;
        let encoder = render(encoder)?;
        match stage {
            VERTEX => encoder.set_vertex_buffers(&buffers, offsets, first),
            FRAGMENT => encoder.set_fragment_buffers(&buffers, offsets, first),
            3 => encoder.set_tile_buffers(&buffers, offsets, first),
            4 => encoder.set_object_buffers(&buffers, offsets, first),
            5 => encoder.set_mesh_buffers(&buffers, offsets, first),
            _ => return Err(bad_stage(stage)),
        }.map_err(e("render buffers"))?;
        Ok(true)
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_set_textures(encoder: *mut NmbEncoder, stage: u32,
    handles: *const *mut NmbTexture, count: usize, first: u64) -> bool {
    guard(false, || {
        let textures = render_slice(handles, count)?.iter()
            .map(|h| optional(*h).map(|t| t.map(|t| &t.0))).collect::<Result<Vec<_>, _>>()?;
        let first = render_binding_first(first, count)?;
        let encoder = render(encoder)?;
        match stage {
            VERTEX => encoder.set_vertex_textures(&textures, first),
            FRAGMENT => encoder.set_fragment_textures(&textures, first),
            3 => encoder.set_tile_textures(&textures, first),
            4 => encoder.set_object_textures(&textures, first),
            5 => encoder.set_mesh_textures(&textures, first),
            _ => return Err(bad_stage(stage)),
        }.map_err(e("render textures"))?;
        Ok(true)
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_set_samplers(encoder: *mut NmbEncoder, stage: u32,
    handles: *const *mut NmbSampler, minimums: *const f32, maximums: *const f32,
    count: usize, first: u64) -> bool {
    guard(false, || {
        let samplers = render_slice(handles, count)?.iter()
            .map(|h| optional(*h).map(|s| s.map(|s| &s.0))).collect::<Result<Vec<_>, _>>()?;
        let clamps = render_clamps(minimums, maximums, count)?;
        let first = render_binding_first(first, count)?;
        let encoder = render(encoder)?;
        match stage {
            VERTEX => encoder.set_vertex_sampler_states(&samplers, clamps, first),
            FRAGMENT => encoder.set_fragment_sampler_states(&samplers, clamps, first),
            3 => encoder.set_tile_sampler_states(&samplers, clamps, first),
            4 => encoder.set_object_sampler_states(&samplers, clamps, first),
            5 => encoder.set_mesh_sampler_states(&samplers, clamps, first),
            _ => return Err(bad_stage(stage)),
        }.map_err(e("render samplers"))?;
        Ok(true)
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_set_store_action(encoder: *mut NmbEncoder, kind: u32, action: u64, index: u64) -> bool {
    guard(false, || {
        let action = StoreAction::from_raw(action).map_err(e("store action"))?;
        let encoder = render(encoder)?;
        match kind {
            0 => encoder.set_color_store_action(action, render_index(index)?),
            1 => encoder.set_depth_store_action(action),
            2 => encoder.set_stencil_store_action(action),
            _ => return Err("invalid attachment kind".into()),
        }.map_err(e("late store action"))?;
        Ok(true)
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_set_store_options(encoder: *mut NmbEncoder, kind: u32, options: u64, index: u64) -> bool {
    guard(false, || {
        let options = StoreActionOptions::from_raw(options).map_err(e("store options"))?;
        let encoder = render(encoder)?;
        match kind {
            0 => encoder.set_color_store_action_options(options, render_index(index)?),
            1 => encoder.set_depth_store_action_options(options),
            2 => encoder.set_stencil_store_action_options(options),
            _ => return Err("invalid attachment kind".into()),
        }.map_err(e("late store options"))?;
        Ok(true)
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_draw_indirect(encoder: *mut NmbEncoder, primitive: u64,
    arguments: *mut NmbBuffer, offset: u64) -> bool {
    guard(false, || {
        render(encoder)?.draw_primitives_indirect(raw::<PrimitiveType>(primitive, "primitive")?,
            &get(arguments)?.0, offset).map_err(e("indirect draw"))?;
        Ok(true)
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_draw_indexed_indirect(encoder: *mut NmbEncoder, primitive: u64,
    index_type: u64, indices: *mut NmbBuffer, index_offset: u64,
    arguments: *mut NmbBuffer, argument_offset: u64) -> bool {
    guard(false, || {
        render(encoder)?.draw_indexed_primitives_indirect(raw::<PrimitiveType>(primitive, "primitive")?,
            raw::<IndexType>(index_type, "index type")?, &get(indices)?.0, index_offset,
            &get(arguments)?.0, argument_offset).map_err(e("indexed indirect draw"))?;
        Ok(true)
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_set_tessellation_buffer(encoder: *mut NmbEncoder, buffer: *mut NmbBuffer,
    offset: u64, stride: u64) -> bool {
    guard(false, || {
        render(encoder)?.set_tessellation_factor_buffer(optional(buffer)?.map(|b| &b.0), offset, stride)
            .map_err(e("tessellation factor buffer"))?;
        Ok(true)
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_set_tessellation_scale(encoder: *mut NmbEncoder, scale: f32) -> bool {
    guard(false, || { render(encoder)?.set_tessellation_factor_scale(scale); Ok(true) })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_set_amplification(encoder: *mut NmbEncoder, count: u64, pairs: *const u32) -> bool {
    guard(false, || {
        let mappings = if pairs.is_null() { None } else {
            let length = usize::try_from(count).ok().and_then(|n| n.checked_mul(2)).ok_or("mapping count overflow")?;
            Some(render_slice(pairs, length)?.chunks_exact(2)
                .map(|p| VertexAmplificationViewMapping::new(p[0], p[1])).collect::<Vec<_>>())
        };
        render(encoder)?.set_vertex_amplification_count(count, mappings.as_deref()).map_err(e("vertex amplification"))?;
        Ok(true)
    })
}

#[cfg(test)]
mod render_extension_tests {
    use super::*;
    #[test]
    fn empty_arrays_allow_null_but_nonempty_arrays_do_not() {
        assert!(render_slice::<u64>(std::ptr::null(), 0).unwrap().is_empty());
        assert!(render_slice::<u64>(std::ptr::null(), 1).is_err());
        assert!(render_slice::<u64>(&0, usize::MAX).is_err());
    }
    #[test]
    fn binding_indices_do_not_wrap() {
        assert_eq!(render_index(u32::MAX as u64).unwrap(), u32::MAX);
        assert!(render_index(u32::MAX as u64 + 1).is_err());
        assert_eq!(render_binding_first(u64::MAX, 0).unwrap(), 0);
        assert!(render_binding_first(u64::MAX, 1).is_err());
    }
    #[test]
    fn lod_clamps_preserve_both_arrays() {
        let (lo, hi) = ([1.0, 3.0], [2.0, 4.0]);
        assert_eq!(render_clamps(lo.as_ptr(), hi.as_ptr(), 2).unwrap(), Some((&lo[..], &hi[..])));
        assert!(render_clamps(lo.as_ptr(), std::ptr::null(), 2).is_err());
        assert!(render_clamps(std::ptr::null(), std::ptr::null(), 2).unwrap().is_none());
    }
    #[test]
    fn depth_clip_uses_the_native_enum() {
        assert_eq!(raw::<DepthClipMode>(0, "clip").unwrap(), DepthClipMode::Clip);
        assert_eq!(raw::<DepthClipMode>(1, "clip").unwrap(), DepthClipMode::Clamp);
        assert!(raw::<DepthClipMode>(2, "clip").is_err());
    }
    #[test]
    fn null_encoder_fails_without_unwinding() {
        assert!(!nmb_render_set_depth_clip(std::ptr::null_mut(), 0));
        assert!(!nmb_render_set_tessellation_scale(std::ptr::null_mut(), 1.0));
        assert!(!nmb_render_set_amplification(std::ptr::null_mut(), 1, std::ptr::null()));
    }
}
