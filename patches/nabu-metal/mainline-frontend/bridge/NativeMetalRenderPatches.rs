// SPDX-License-Identifier: MIT
#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_all_stages() -> u64 { RenderStages::ALL_KNOWN.as_raw() as u64 }

#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_use_heaps(encoder: *mut NmbEncoder, pointers: *const *mut NmbHeap,
    count: usize, stages: u64) -> bool {
    guard(false, || {
        let heaps = render_slice(pointers, count)?.iter().map(|p| get(*p).map(|h| &h.0))
            .collect::<Result<Vec<_>, _>>()?;
        render(encoder)?.use_heaps(&heaps, raw::<RenderStages>(stages, "render stages")?).map_err(e("use heaps"))?;
        Ok(true)
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_draw_patches(encoder: *mut NmbEncoder, points: u64, start: u64, count: u64,
    patches: *mut NmbBuffer, patch_offset: u64, instances: u64, base_instance: u64) -> bool {
    guard(false, || {
        render(encoder)?.draw_patches(render_index(points)?, render_index(start)?, render_index(count)?,
            optional(patches)?.map(|b| &b.0), patch_offset, render_index(instances)?, render_index(base_instance)?)
            .map_err(e("patch draw"))?;
        Ok(true)
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_draw_patches_indirect(encoder: *mut NmbEncoder, points: u64,
    patches: *mut NmbBuffer, patch_offset: u64, arguments: *mut NmbBuffer, argument_offset: u64) -> bool {
    guard(false, || {
        render(encoder)?.draw_patches_indirect(render_index(points)?, optional(patches)?.map(|b| &b.0),
            patch_offset, &get(arguments)?.0, argument_offset).map_err(e("indirect patch draw"))?;
        Ok(true)
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_draw_indexed_patches(encoder: *mut NmbEncoder, points: u64,
    start: u64, count: u64, patches: *mut NmbBuffer, patch_offset: u64, indices: *mut NmbBuffer,
    index_offset: u64, instances: u64, base_instance: u64) -> bool {
    guard(false, || {
        render(encoder)?.draw_indexed_patches(render_index(points)?, render_index(start)?, render_index(count)?,
            optional(patches)?.map(|b| &b.0), patch_offset, &get(indices)?.0, index_offset,
            render_index(instances)?, render_index(base_instance)?).map_err(e("indexed patch draw"))?;
        Ok(true)
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_draw_indexed_patches_indirect(encoder: *mut NmbEncoder, points: u64,
    patches: *mut NmbBuffer, patch_offset: u64, indices: *mut NmbBuffer, index_offset: u64,
    arguments: *mut NmbBuffer, argument_offset: u64) -> bool {
    guard(false, || {
        render(encoder)?.draw_indexed_patches_indirect(render_index(points)?, optional(patches)?.map(|b| &b.0),
            patch_offset, &get(indices)?.0, index_offset, &get(arguments)?.0, argument_offset)
            .map_err(e("indexed indirect patch draw"))?;
        Ok(true)
    })
}
