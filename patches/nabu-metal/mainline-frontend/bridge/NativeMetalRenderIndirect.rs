// SPDX-License-Identifier: MIT
use metal2vulkan::metal::IndirectCommandType;
use metal2vulkan_runtime::{
    DrawPrimitiveType, IndirectCommandBuffer, IndirectCommandBufferDescriptor,
    IndirectRenderCommand,IndirectComputeCommand,
};

pub struct NmbIndirectCommandBuffer(IndirectCommandBuffer);
pub struct NmbIndirectRenderCommand(IndirectRenderCommand);
pub struct NmbIndirectComputeCommand(IndirectComputeCommand);

#[repr(C)]
pub struct NmbIndirectCommandBufferDescriptor {
    pub command_types: u64,
    pub inherit_pipeline: u64,
    pub inherit_buffers: u64,
    pub vertex_buffers: u64,
    pub fragment_buffers: u64,
    pub kernel_buffers: u64,
    pub ray_tracing: u64,
}

const _: () = assert!(std::mem::size_of::<NmbIndirectCommandBufferDescriptor>() == 56);
const _: () = assert!(std::mem::align_of::<NmbIndirectCommandBufferDescriptor>() == 8);

fn indirect_descriptor(
    d: &NmbIndirectCommandBufferDescriptor,
) -> Result<IndirectCommandBufferDescriptor, String> {
    if d.ray_tracing != 0 {
        return Err("indirect command buffer ray tracing is not implemented".into());
    }
    if d.command_types & !0x6f != 0 {
        return Err(
            "unsupported indirect command type (mesh requires complete mesh pipeline support)".into(),
        );
    }
    let mut out = IndirectCommandBufferDescriptor::default();
    out.command_types = raw::<IndirectCommandType>(d.command_types, "indirect command types")?;
    out.inherit_pipeline_state = d.inherit_pipeline != 0;
    out.inherit_buffers = d.inherit_buffers != 0;
    out.max_vertex_buffer_bind_count = render_index(d.vertex_buffers)?;
    out.max_fragment_buffer_bind_count = render_index(d.fragment_buffers)?;
    out.max_kernel_buffer_bind_count = render_index(d.kernel_buffers)?;
    Ok(out)
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_indirect_compute_command(p:*mut NmbIndirectCommandBuffer,index:u64)->*mut NmbIndirectComputeCommand {
 guard(std::ptr::null_mut(),||Ok(boxed(NmbIndirectComputeCommand(get(p)?.0.indirect_compute_command_at(index).map_err(e("indirect compute command"))?))))
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_indirect_compute_release(p:*mut NmbIndirectComputeCommand){release(p)}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_indirect_compute_pipeline(p:*mut NmbIndirectComputeCommand,state:*mut NmbComputePipeline)->bool {
 guard(false,||{get(p)?.0.set_compute_pipeline_state(&get(state)?.0).map_err(e("indirect compute pipeline"))?;Ok(true)})
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_indirect_compute_buffer(p:*mut NmbIndirectComputeCommand,buffer:*mut NmbBuffer,offset:u64,index:u64)->bool {
 guard(false,||{get(p)?.0.set_kernel_buffer(optional(buffer)?.map(|v|&v.0),offset,render_index(index)?).map_err(e("indirect compute buffer"))?;Ok(true)})
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_indirect_compute_operation(p:*mut NmbIndirectComputeCommand,operation:u32,values:*const u64)->bool {
 guard(false,||{
  let p=&get(p)?.0;
  match operation {
   0|1=>{let v=render_slice(values,6)?;let grid=Size::new(v[0],v[1],v[2]);let local=Size::new(v[3],v[4],v[5]);
    if operation==0{p.concurrent_dispatch_threadgroups(grid,local)}else{p.concurrent_dispatch_threads(grid,local)}},
   2=>p.set_barrier(),3=>p.clear_barrier(),4=>p.reset(),
   5=>{let v=render_slice(values,2)?;p.set_threadgroup_memory_length(render_index(v[0])?,render_index(v[1])?)},
   6=>{let v=render_slice(values,6)?;p.set_stage_in_region(Region::new_3d(v[0],v[1],v[2],v[3],v[4],v[5]))},
   7=>{let v=render_slice(values,2)?;p.set_imageblock_size(v[0],v[1])},
   _=>return Err("unknown indirect compute operation".into()),
  }.map_err(e("indirect compute operation"))?;Ok(true)
 })
}

fn indirect_range(location: u64, length: u64) -> Result<std::ops::Range<u64>, String> {
    Ok(location
        ..location
            .checked_add(length)
            .ok_or("indirect command range overflow")?)
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_indirect_new(
    device: *mut NmbDevice,
    descriptor: *const NmbIndirectCommandBufferDescriptor,
    count: u64,
    resource_options: u64,
) -> *mut NmbIndirectCommandBuffer {
    guard(std::ptr::null_mut(), || {
        let descriptor = indirect_descriptor(get(descriptor)?)?;
        Ok(boxed(NmbIndirectCommandBuffer(
            get(device)?
                .0
                .new_indirect_command_buffer(&descriptor, count, options(resource_options)?)
                .map_err(e("indirect command buffer"))?,
        )))
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_indirect_release(buffer: *mut NmbIndirectCommandBuffer) {
    release(buffer)
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_indirect_size(buffer: *const NmbIndirectCommandBuffer) -> u64 {
    guard(0, || Ok(get(buffer)?.0.size()))
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_indirect_gpu_id(buffer: *const NmbIndirectCommandBuffer) -> u64 {
    guard(0, || Ok(get(buffer)?.0.gpu_resource_id().0))
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_indirect_allocated_size(buffer: *const NmbIndirectCommandBuffer) -> u64 {
    guard(0, || Ok(get(buffer)?.0.allocated_size()))
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_indirect_options(buffer: *const NmbIndirectCommandBuffer) -> u64 {
    guard(0, || Ok(get(buffer)?.0.resource_options().raw()))
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_indirect_purgeable(buffer: *mut NmbIndirectCommandBuffer, state: u64) -> u64 {
    guard(0, || {
        Ok(get(buffer)?
            .0
            .set_purgeable_state(
                PurgeableState::from_raw(state).map_err(e("indirect purgeable state"))?,
            )
            .map_err(e("indirect purgeable state"))?
            .raw())
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_indirect_reset(
    buffer: *mut NmbIndirectCommandBuffer,
    location: u64,
    length: u64,
) -> bool {
    guard(false, || {
        get(buffer)?
            .0
            .reset_with_range(indirect_range(location, length)?)
            .map_err(e("reset indirect range"))?;
        Ok(true)
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_indirect_render_command(
    buffer: *mut NmbIndirectCommandBuffer,
    index: u64,
) -> *mut NmbIndirectRenderCommand {
    guard(std::ptr::null_mut(), || {
        Ok(boxed(NmbIndirectRenderCommand(
            get(buffer)?
                .0
                .indirect_render_command_at(index)
                .map_err(e("indirect render command"))?,
        )))
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_indirect_render_release(command: *mut NmbIndirectRenderCommand) {
    release(command)
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_indirect_render_pipeline(
    command: *mut NmbIndirectRenderCommand,
    pipeline: *mut NmbRenderPipeline,
) -> bool {
    guard(false, || {
        get(command)?
            .0
            .set_render_pipeline_state(&get(pipeline)?.0)
            .map_err(e("indirect render pipeline"))?;
        Ok(true)
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_indirect_render_buffer(
    command: *mut NmbIndirectRenderCommand,
    stage: u32,
    buffer: *mut NmbBuffer,
    offset: u64,
    index: u64,
) -> bool {
    guard(false, || {
        let command = &get(command)?.0;
        let buffer = optional(buffer)?.map(|b| &b.0);
        let index = render_index(index)?;
        match stage {
            VERTEX => command.set_vertex_buffer(buffer, offset, index),
            FRAGMENT => command.set_fragment_buffer(buffer, offset, index),
            _ => return Err(bad_stage(stage)),
        }
        .map_err(e("indirect buffer"))?;
        Ok(true)
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_indirect_render_draw(
    command: *mut NmbIndirectRenderCommand,
    primitive: u64,
    start: u64,
    count: u64,
    instances: u64,
    base_instance: u64,
) -> bool {
    guard(false, || {
        get(command)?
            .0
            .draw_primitives(
                DrawPrimitiveType::from_raw(primitive).map_err(e("primitive"))?,
                start,
                count,
                instances,
                base_instance,
            )
            .map_err(e("indirect draw"))?;
        Ok(true)
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_indirect_render_draw_indexed(
    command: *mut NmbIndirectRenderCommand,
    primitive: u64,
    count: u64,
    index_type: u64,
    indices: *mut NmbBuffer,
    offset: u64,
    instances: u64,
    base_vertex: i64,
    base_instance: u64,
) -> bool {
    guard(false, || {
        get(command)?
            .0
            .draw_indexed_primitives(
                DrawPrimitiveType::from_raw(primitive).map_err(e("primitive"))?,
                count,
                raw::<IndexType>(index_type, "index type")?,
                &get(indices)?.0,
                offset,
                instances,
                base_vertex,
                base_instance,
            )
            .map_err(e("indirect indexed draw"))?;
        Ok(true)
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_indirect_render_draw_patches(
    command: *mut NmbIndirectRenderCommand,
    points: u64,
    start: u64,
    count: u64,
    patches: *mut NmbBuffer,
    patch_offset: u64,
    instances: u64,
    base_instance: u64,
    factors: *mut NmbBuffer,
    factor_offset: u64,
    factor_stride: u64,
) -> bool {
    guard(false, || {
        get(command)?
            .0
            .draw_patches(
                points,
                start,
                count,
                optional(patches)?.map(|b| &b.0),
                patch_offset,
                instances,
                base_instance,
                &get(factors)?.0,
                factor_offset,
                factor_stride,
            )
            .map_err(e("indirect patch draw"))?;
        Ok(true)
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_indirect_render_draw_indexed_patches(
    command: *mut NmbIndirectRenderCommand,
    points: u64,
    start: u64,
    count: u64,
    patches: *mut NmbBuffer,
    patch_offset: u64,
    indices: *mut NmbBuffer,
    index_offset: u64,
    instances: u64,
    base_instance: u64,
    factors: *mut NmbBuffer,
    factor_offset: u64,
    factor_stride: u64,
) -> bool {
    guard(false, || {
        get(command)?
            .0
            .draw_indexed_patches(
                points,
                start,
                count,
                optional(patches)?.map(|b| &b.0),
                patch_offset,
                optional(indices)?.map(|b| &b.0),
                index_offset,
                instances,
                base_instance,
                &get(factors)?.0,
                factor_offset,
                factor_stride,
            )
            .map_err(e("indirect indexed patch draw"))?;
        Ok(true)
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_indirect_render_barrier(
    command: *mut NmbIndirectRenderCommand,
    enabled: bool,
) -> bool {
    guard(false, || {
        let command = &get(command)?.0;
        (if enabled {
            command.set_barrier()
        } else {
            command.clear_barrier()
        })
        .map_err(e("indirect render barrier"))?;
        Ok(true)
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_indirect_render_reset(command: *mut NmbIndirectRenderCommand) -> bool {
    guard(false, || {
        get(command)?
            .0
            .reset()
            .map_err(e("reset indirect command"))?;
        Ok(true)
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_execute_indirect(
    encoder: *mut NmbEncoder,
    buffer: *mut NmbIndirectCommandBuffer,
    location: u64,
    length: u64,
) -> bool {
    guard(false, || {
        render(encoder)?
            .execute_commands_in_buffer(&get(buffer)?.0, indirect_range(location, length)?)
            .map_err(e("execute indirect commands"))?;
        Ok(true)
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_execute_indirect_range(
    encoder: *mut NmbEncoder,
    buffer: *mut NmbIndirectCommandBuffer,
    arguments: *mut NmbBuffer,
    offset: u64,
) -> bool {
    guard(false, || {
        render(encoder)?
            .execute_commands_in_buffer_indirect(&get(buffer)?.0, &get(arguments)?.0, offset)
            .map_err(e("execute GPU indirect range"))?;
        Ok(true)
    })
}

#[cfg(test)]
mod render_indirect_tests {
    use super::*;
    #[test]
    fn indirect_descriptor_preserves_classic_fields() {
        let input = NmbIndirectCommandBufferDescriptor {
            command_types: 15,
            inherit_pipeline: 1,
            inherit_buffers: 1,
            vertex_buffers: 7,
            fragment_buffers: 5,
            kernel_buffers: 3,
            ray_tracing: 0,
        };
        let out = indirect_descriptor(&input).unwrap();
        assert_eq!(out.command_types.as_raw(), 15);
        assert!(out.inherit_pipeline_state && out.inherit_buffers);
        assert_eq!(
            (
                out.max_vertex_buffer_bind_count,
                out.max_fragment_buffer_bind_count,
                out.max_kernel_buffer_bind_count
            ),
            (7, 5, 3)
        );
    }
    #[test]
    fn indirect_range_does_not_wrap() {
        assert_eq!(indirect_range(3, 2).unwrap(), 3..5);
        assert_eq!(indirect_range(u64::MAX, 0).unwrap(), u64::MAX..u64::MAX);
        assert!(indirect_range(u64::MAX, 1).is_err());
    }
}
