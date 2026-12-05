// SPDX-License-Identifier: MIT
use metal2vulkan::pipeline::LinkedFunctions;
use metal2vulkan_runtime::{FunctionHandle, VisibleFunctionTable, VisibleFunctionTableDescriptor};

#[unsafe(no_mangle)]
pub extern "C" fn nmb_function_options(function: *const NmbFunction) -> u64 {
    guard(0, || Ok(get(function)?.0.options().as_raw() as u64))
}

pub struct NmbFunctionHandle(FunctionHandle);
pub struct NmbVisibleTable(VisibleFunctionTable);
pub struct NmbLinkedFunctions(LinkedFunctions);

#[repr(C)]
pub struct NmbRenderLinks {
    vertex: *const NmbLinkedFunctions,
    fragment: *const NmbLinkedFunctions,
    vertex_depth: u64,
    fragment_depth: u64,
    alpha_to_coverage: u64,
    alpha_to_one: u64,
    vertex_libraries: NmbStageLibraries,
    fragment_libraries: NmbStageLibraries,
    vertex_adding:u64,
    fragment_adding:u64,
    vertex_mutability:[u64;31],
    fragment_mutability:[u64;31],
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_links_new() -> *mut NmbLinkedFunctions {
    boxed(NmbLinkedFunctions(LinkedFunctions::new()))
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_links_release(p: *mut NmbLinkedFunctions) { release(p) }

#[unsafe(no_mangle)]
pub unsafe extern "C" fn nmb_render_links_set(p: *mut NmbLinkedFunctions, kind: u32,
    group: *const c_char, handles: *const *mut NmbFunction, count: usize) -> bool {
    guard(false, || {
        let links = &mut get_mut(p)?.0;
        let functions = render_slice(handles, count)?.iter()
            .map(|f| Ok(get(*f)?.0.linked_function())).collect::<Result<Vec<_>, String>>()?;
        match kind {
            0 => links.functions = functions,
            1 => links.binary_functions = functions,
            2 => links.private_functions = functions,
            3 => { links.groups.insert(unsafe { CStr::from_ptr(group) }.to_str()
                .map_err(e("group name"))?.to_owned(), functions); }
            _ => return Err("unknown linked function list".into()),
        }
        Ok(true)
    })
}

fn linked_render_descriptor(base: *const NmbRenderPipelineDescriptor, extra: *const NmbRenderPipelineExtra,
    links: *const NmbRenderLinks) -> Result<RenderPipelineDescriptor, String> {
    let mut out = extended_render_descriptor(base, extra)?;
    let links = get(links)?;
    if let (StageSource::Function(stage), Some(linked)) = (&mut out.vertex, optional(links.vertex)?) {
        stage.linked = linked.0.clone();
    }
    if let (Some(StageSource::Function(stage)), Some(linked)) = (&mut out.fragment, optional(links.fragment)?) {
        stage.linked = linked.0.clone();
    }
    out.max_vertex_call_stack_depth = render_index(links.vertex_depth)?;
    out.max_fragment_call_stack_depth = render_index(links.fragment_depth)?;
    out.alpha_to_coverage = links.alpha_to_coverage != 0;
    out.alpha_to_one = links.alpha_to_one != 0;
    coverage_stage_libraries(&mut out.vertex,&links.vertex_libraries)?;
    if let Some(stage)=&mut out.fragment {coverage_stage_libraries(stage,&links.fragment_libraries)?;}
    out.support_adding_vertex_binary_functions=links.vertex_adding!=0;
    out.support_adding_fragment_binary_functions=links.fragment_adding!=0;
    for (index,&value) in links.vertex_mutability.iter().enumerate(){
        out.vertex_buffers.insert(index as u32,raw::<metal2vulkan::metal::Mutability>(value,"vertex mutability")?);
    }
    for (index,&value) in links.fragment_mutability.iter().enumerate(){
        out.fragment_buffers.insert(index as u32,raw::<metal2vulkan::metal::Mutability>(value,"fragment mutability")?);
    }
    Ok(out)
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn nmb_render_pipeline_new_linked(device: *mut NmbDevice,
    base: *const NmbRenderPipelineDescriptor, options: *const NmbPipelineOptions,
    extra: *const NmbRenderPipelineExtra, links: *const NmbRenderLinks) -> *mut NmbRenderPipeline {
    guard(std::ptr::null_mut(), || Ok(boxed(NmbRenderPipeline(get(device)?.0.new_render_pipeline_state(
        &linked_render_descriptor(base, extra, links)?, &unsafe { pipeline_options(options)? })
        .map_err(e("render pipeline"))?))))
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_binary_archive_add_render_linked(archive: *mut NmbBinaryArchive,
    base: *const NmbRenderPipelineDescriptor, extra: *const NmbRenderPipelineExtra,
    links: *const NmbRenderLinks) -> bool {
    guard(false, || {
        get(archive)?.0.add_render_pipeline_functions(&linked_render_descriptor(base, extra, links)?)
            .map_err(e("archive render pipeline"))?;
        Ok(true)
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_function_handle(p: *mut NmbRenderPipeline, f: *mut NmbFunction,
    stage: u64) -> *mut NmbFunctionHandle {
    guard(std::ptr::null_mut(), || Ok(get(p)?.0.function_handle(&get(f)?.0,
        raw::<RenderStages>(stage, "render stage")?).map_err(e("function handle"))?
        .map(|h| boxed(NmbFunctionHandle(h))).unwrap_or(std::ptr::null_mut())))
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_function_handle_release(p: *mut NmbFunctionHandle) { release(p) }
#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_visible_table(p: *mut NmbRenderPipeline, count: u64,
    stage: u64) -> *mut NmbVisibleTable {
    guard(std::ptr::null_mut(), || Ok(boxed(NmbVisibleTable(get(p)?.0.new_visible_function_table(
        &VisibleFunctionTableDescriptor::new(count), raw::<RenderStages>(stage, "render stage")?)
        .map_err(e("visible function table"))?))))
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_visible_table_release(p: *mut NmbVisibleTable) { release(p) }
#[unsafe(no_mangle)]
pub extern "C" fn nmb_visible_table_id(p: *mut NmbVisibleTable) -> u64 {
    guard(0, || Ok(get(p)?.0.gpu_resource_id().0))
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_visible_table_size(p: *mut NmbVisibleTable) -> u64 {
    guard(0, || Ok(get(p)?.0.allocated_size()))
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_visible_table_set(table: *mut NmbVisibleTable, handles: *const *mut NmbFunctionHandle,
    count: usize, first: u64) -> bool {
    guard(false, || {
        let entries = render_slice(handles, count)?.iter().map(|h| optional(*h).map(|h| h.map(|v| &v.0)))
            .collect::<Result<Vec<_>, _>>()?;
        get(table)?.0.set_functions(&entries, render_binding_first(first, count)?).map_err(e("set table entries"))?;
        Ok(true)
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_bind_tables(enc: *mut NmbEncoder, stage: u32, tables: *const *mut NmbVisibleTable,
    count: usize, first: u64) -> bool {
    guard(false, || {
        let values = render_slice(tables, count)?.iter().map(|h| optional(*h).map(|h| h.map(|v| &v.0)))
            .collect::<Result<Vec<_>, _>>()?;
        let first = render_binding_first(first, count)?;
        match stage {
            VERTEX => render(enc)?.set_vertex_visible_function_tables(&values, first),
            FRAGMENT => render(enc)?.set_fragment_visible_function_tables(&values, first),
            COMPUTE => compute(enc)?.set_visible_function_tables(&values, first),
            3 => render(enc)?.set_tile_visible_function_tables(&values, first),
            _ => return Err(bad_stage(stage)),
        }.map_err(e("bind visible function tables"))?;
        Ok(true)
    })
}
