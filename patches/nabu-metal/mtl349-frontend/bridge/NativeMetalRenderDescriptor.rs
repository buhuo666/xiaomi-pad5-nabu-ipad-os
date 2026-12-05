// SPDX-License-Identifier: MIT
use metal2vulkan::metal::{PatchType, TessellationPartitionMode, TessellationFactorFormat,
    TessellationFactorStepFunction, TessellationControlPointIndexType};
use metal2vulkan::pipeline::TessellationDescriptor;

#[repr(C)]
pub struct NmbRenderPipelineExtra {
    pub amplification: u64,
    pub max_factor: u64,
    pub partition: u64,
    pub format: u64,
    pub step: u64,
    pub winding: u64,
    pub index_type: u64,
    pub scale_enabled: u64,
    pub indirect: u64,
}

const _: () = assert!(std::mem::size_of::<NmbRenderPipelineExtra>() == 72);
const _: () = assert!(std::mem::align_of::<NmbRenderPipelineExtra>() == 8);

fn tessellation_extra(d: &NmbRenderPipelineExtra) -> Result<TessellationDescriptor, String> {
    let mut out = TessellationDescriptor::default();
    out.max_tessellation_factor = render_index(d.max_factor)?;
    out.partition_mode = raw::<TessellationPartitionMode>(d.partition, "tessellation partition")?;
    out.factor_format = raw::<TessellationFactorFormat>(d.format, "tessellation format")?;
    out.factor_step_function = raw::<TessellationFactorStepFunction>(d.step, "tessellation step")?;
    out.output_winding_order = raw::<Winding>(d.winding, "tessellation winding")?;
    out.control_point_index_type = raw::<TessellationControlPointIndexType>(d.index_type, "tessellation indices")?;
    out.factor_scale_enabled = d.scale_enabled != 0;
    Ok(out)
}

fn extended_render_descriptor(base: *const NmbRenderPipelineDescriptor, extra: *const NmbRenderPipelineExtra)
    -> Result<RenderPipelineDescriptor, String> {
    let d = get(extra)?;
    let mut out = render_descriptor(base)?;
    out.max_vertex_amplification_count = render_index(d.amplification)?;
    out.support_indirect_command_buffers = d.indirect != 0;
    if get(get(base)?.vertex)?.0.patch_type().map_err(e("patch type"))? != PatchType::None {
        out.tessellation = Some(tessellation_extra(d)?);
    }
    Ok(out)
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn nmb_render_pipeline_new_extended(device: *mut NmbDevice,
    descriptor: *const NmbRenderPipelineDescriptor, options: *const NmbPipelineOptions,
    extra: *const NmbRenderPipelineExtra) -> *mut NmbRenderPipeline {
    guard(std::ptr::null_mut(), || {
        let descriptor = extended_render_descriptor(descriptor, extra)?;
        // Same borrowed options contract as the original entry point.
        let options = unsafe { pipeline_options(options)? };
        Ok(boxed(NmbRenderPipeline(get(device)?.0.new_render_pipeline_state(&descriptor, &options)
            .map_err(e("render pipeline"))?)))
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_binary_archive_add_render_extended(archive: *mut NmbBinaryArchive,
    descriptor: *const NmbRenderPipelineDescriptor, extra: *const NmbRenderPipelineExtra) -> bool {
    guard(false, || {
        get(archive)?.0.add_render_pipeline_functions(&extended_render_descriptor(descriptor, extra)?)
            .map_err(e("archive render pipeline"))?;
        Ok(true)
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_function_patch_type(function: *const NmbFunction) -> u64 {
    guard(0, || Ok(get(function)?.0.patch_type().map_err(e("patch type"))?.as_raw() as u64))
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_function_patch_count(function: *const NmbFunction) -> i64 {
    guard(-1, || Ok(get(function)?.0.patch_control_point_count().map_err(e("patch count"))?.map(i64::from).unwrap_or(-1)))
}

#[cfg(test)]
mod render_descriptor_tests {
    use super::*;
    #[test]
    fn tessellation_fields_are_not_dropped() {
        let extra = NmbRenderPipelineExtra { amplification: 2, max_factor: 32, partition: 2,
            format: 0, step: 1, winding: 1, index_type: 2, scale_enabled: 1, indirect: 1 };
        let out = tessellation_extra(&extra).unwrap();
        assert_eq!(out.max_tessellation_factor, 32);
        assert_eq!(out.partition_mode.as_raw(), 2);
        assert_eq!(out.factor_step_function.as_raw(), 1);
        assert_eq!(out.output_winding_order.as_raw(), 1);
        assert_eq!(out.control_point_index_type.as_raw(), 2);
        assert!(out.factor_scale_enabled);
        assert_eq!(std::mem::size_of::<NmbRenderPipelineExtra>(), 72);
    }
}
