// SPDX-License-Identifier: MIT
// Included in NativeMetalObjects.rs so the existing typed handle ownership is shared.
use metal2vulkan::bind::ArgumentDescriptor;
use metal2vulkan::metal::BindingAccess;
use metal2vulkan_runtime::{ArgumentEncoder,RenderPipelineFunctionsDescriptor};
use metal2vulkan_runtime::DynamicLibrary;
use metal2vulkan::pipeline::{StageInputDescriptor,StageInputAttributeDescriptor,StageInputLayoutDescriptor,TileRenderPipelineDescriptor};
pub struct NmbDynamicLibrary(DynamicLibrary);
#[repr(C)]
pub struct NmbStageLibraries {preloaded:*const *mut NmbDynamicLibrary,count:usize}
#[repr(C)]
pub struct NmbCoverageComputeExtra {
 linked:*const NmbLinkedFunctions,libraries:NmbStageLibraries,
 stage_input:u64,index_type:u64,index_buffer_index:u64,
 attributes:[NmbVertexAttribute;31],layouts:[NmbVertexLayout;31],
}
#[repr(C)]
pub struct NmbCoverageTileDescriptor {
 compute:NmbComputePipelineDescriptor,extra:NmbCoverageComputeExtra,
 formats:[u64;8],samples:u64,matches_tile_size:u64,
}
fn coverage_stage_libraries(stage:&mut StageSource,input:&NmbStageLibraries)->Result<(),String> {
 if let StageSource::Function(stage)=stage {
  stage.libraries.preloaded=render_slice(input.preloaded,input.count)?.iter()
   .map(|v|Ok(get(*v)?.0.preloaded_library())).collect::<Result<Vec<_>,String>>()?;
 } Ok(())
}
fn coverage_compute_descriptor(base:*const NmbComputePipelineDescriptor,extra:*const NmbCoverageComputeExtra)->Result<ComputePipelineDescriptor,String> {
 let mut out=compute_descriptor(base)?;let x=get(extra)?;
 if let (StageSource::Function(stage),Some(linked))=(&mut out.kernel,optional(x.linked)?){stage.linked=linked.0.clone();}
 coverage_stage_libraries(&mut out.kernel,&x.libraries)?;
 if x.stage_input!=0 {
  let mut stage=StageInputDescriptor::new();stage.index_type=raw::<IndexType>(x.index_type,"stage input index type")?;
  stage.index_buffer_index=render_index(x.index_buffer_index)?;
  for (index,a) in x.attributes.iter().enumerate(){if a.format!=0 {
   stage.attributes.insert(index as u32,StageInputAttributeDescriptor::new(raw::<metal2vulkan::metal::AttributeFormat>(a.format,"stage attribute")?,render_index(a.offset)?,render_index(a.buffer)?));
  }}
  for (index,l) in x.layouts.iter().enumerate(){
   let mut layout=StageInputLayoutDescriptor::new(Some(render_index(l.stride)?));
   layout.step_function=raw::<metal2vulkan::metal::StepFunction>(l.step_function,"stage input step")?;
   layout.step_rate=render_index(l.step_rate)?;stage.layouts.insert(index as u32,layout);
  }out.stage_input=Some(stage);
 } Ok(out)
}
fn coverage_tile_descriptor(input:*const NmbCoverageTileDescriptor)->Result<TileRenderPipelineDescriptor,String> {
 let d=get(input)?;let c=coverage_compute_descriptor(&d.compute,&d.extra)?;
 let mut tile=TileRenderPipelineDescriptor::new(c.kernel);
 for (target,&format) in tile.color_attachment_formats.iter_mut().zip(d.formats.iter()){*target=optional_format(format)?;}
 tile.raster_sample_count=render_index(d.samples)?;tile.threadgroup_size_matches_tile_size=d.matches_tile_size!=0;
 tile.max_total_threads_per_threadgroup=c.max_total_threads_per_threadgroup;
 tile.max_call_stack_depth=c.max_call_stack_depth;tile.support_adding_binary_functions=c.support_adding_binary_functions;
 tile.buffers=c.buffers;Ok(tile)
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_dynamic_library(device:*mut NmbDevice,library:*mut NmbLibrary,path:*const c_char)->*mut NmbDynamicLibrary {
 guard(std::ptr::null_mut(),||{
  let d=&get(device)?.0;
  let library=if path.is_null(){d.new_dynamic_library(&get(library)?.0)}else{
   let path=unsafe{CStr::from_ptr(path)}.to_str().map_err(e("dynamic library path"))?;d.new_dynamic_library_with_url(std::path::Path::new(path))
  }.map_err(e("dynamic library"))?;Ok(boxed(NmbDynamicLibrary(library)))
 })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_dynamic_release(p:*mut NmbDynamicLibrary){release(p)}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_dynamic_name(p:*const NmbDynamicLibrary,out:*mut c_char,size:usize)->usize {
 guard(usize::MAX,||Ok(copy_out(get(p)?.0.install_name(),out,size)))
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_dynamic_serialize(p:*mut NmbDynamicLibrary,path:*const c_char)->bool {
 guard(false,||{let path=unsafe{CStr::from_ptr(path)}.to_str().map_err(e("dynamic library path"))?;
  get(p)?.0.serialize_to_url(std::path::Path::new(path)).map_err(e("dynamic library serialize"))?;Ok(true)})
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_compute_create(device:*mut NmbDevice,base:*const NmbComputePipelineDescriptor,extra:*const NmbCoverageComputeExtra,options:*const NmbPipelineOptions)->*mut NmbComputePipeline {
 guard(std::ptr::null_mut(),||Ok(boxed(NmbComputePipeline(get(device)?.0.new_compute_pipeline_state(&coverage_compute_descriptor(base,extra)?,&unsafe{pipeline_options(options)?}).map_err(e("compute pipeline"))?))))
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_compute_archive(p:*mut NmbBinaryArchive,base:*const NmbComputePipelineDescriptor,extra:*const NmbCoverageComputeExtra)->bool {
 guard(false,||{get(p)?.0.add_compute_pipeline_functions(&coverage_compute_descriptor(base,extra)?).map_err(e("archive compute pipeline"))?;Ok(true)})
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_tile_create(device:*mut NmbDevice,d:*const NmbCoverageTileDescriptor,options:*const NmbPipelineOptions)->*mut NmbRenderPipeline {
 guard(std::ptr::null_mut(),||Ok(boxed(NmbRenderPipeline(get(device)?.0.new_tile_render_pipeline_state(&coverage_tile_descriptor(d)?,&unsafe{pipeline_options(options)?}).map_err(e("tile pipeline"))?))))
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_tile_archive(p:*mut NmbBinaryArchive,d:*const NmbCoverageTileDescriptor)->bool {
 guard(false,||{get(p)?.0.add_tile_render_pipeline_functions(&coverage_tile_descriptor(d)?).map_err(e("archive tile pipeline"))?;Ok(true)})
}

#[repr(C)]
pub struct NmbCoverageArgumentDescriptor {
    ty:u64,index:u64,array_length:u64,access:u64,texture_type:u64,constant_alignment:u64,
}
pub struct NmbArgumentEncoder(ArgumentEncoder);

#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_library_install_name(p:*const NmbLibrary,out:*mut c_char,size:usize)->usize {
    guard(usize::MAX,||Ok(get(p)?.0.install_name().map_or(0,|s|copy_out(s,out,size))))
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_function_attribute_count(p:*const NmbFunction,stage:bool)->i64 {
    guard(-2,||Ok((if stage {get(p)?.0.stage_input_attributes()}else{get(p)?.0.vertex_attributes()})
        .map_err(e("function attributes"))?.map_or(-1,|a|a.len() as i64)))
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_function_attribute(p:*const NmbFunction,stage:bool,index:u64,info:*mut u64,out:*mut c_char,size:usize)->usize {
    guard(usize::MAX,||{
        let values=(if stage {get(p)?.0.stage_input_attributes()}else{get(p)?.0.vertex_attributes()})
            .map_err(e("function attributes"))?.ok_or("no function attributes")?;
        let a=values.get(usize::try_from(index).map_err(e("attribute index"))?).ok_or("attribute index out of range")?;
        if !info.is_null(){unsafe{std::ptr::copy_nonoverlapping([
            u64::from(a.attribute_index()),a.attribute_type().as_raw() as u64,u64::from(a.is_active()),
            u64::from(a.is_patch_data()),u64::from(a.is_patch_control_point_data())].as_ptr(),info,5);}}
        Ok(copy_out(a.name(),out,size))
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_function_constant_count(p:*const NmbFunction)->i64 {
    guard(-1,||Ok(get(p)?.0.function_constants_dictionary().map_err(e("function constants"))?.len() as i64))
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_function_constant(p:*const NmbFunction,index:u64,info:*mut u64,out:*mut c_char,size:usize)->usize {
    guard(usize::MAX,||{
        let values=get(p)?.0.function_constants_dictionary().map_err(e("function constants"))?;
        let (_,v)=values.iter().nth(usize::try_from(index).map_err(e("constant index"))?).ok_or("constant index out of range")?;
        if !info.is_null(){unsafe{std::ptr::copy_nonoverlapping([
            v.data_type().as_raw() as u64,u64::from(v.index()),u64::from(v.is_required())].as_ptr(),info,3);}}
        Ok(copy_out(v.name(),out,size))
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_compute_query(p:*const NmbComputePipeline,kind:u64,out:*mut u64)->bool {
    guard(false,||{
        let p=&get(p)?.0;
        let v=match kind {0=>u64::from(p.static_threadgroup_memory_length()),1=>u64::from(p.support_indirect_command_buffers()),
            2=>p.gpu_resource_id().0,_=>return Err("unknown compute property".into())};
        *get_mut(out)?=v;Ok(true)
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_render_query(p:*const NmbRenderPipeline,kind:u64,out:*mut u64)->bool {
    guard(false,||{
        let p=&get(p)?.0;
        let v=match kind {0=>u64::from(p.max_total_threads_per_threadgroup()),1=>u64::from(p.threadgroup_size_matches_tile_size()),
            2=>p.imageblock_sample_length().map_err(e("imageblock sample length"))?,3=>u64::from(p.support_indirect_command_buffers()),
            4=>p.gpu_resource_id().0,_=>return Err("unknown render property".into())};
        *get_mut(out)?=v;Ok(true)
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_compute_imageblock(p:*const NmbComputePipeline,size:*const u64,out:*mut u64)->bool {
    guard(false,||{let s=render_slice(size,3)?;*get_mut(out)?=get(p)?.0.imageblock_memory_length_for_dimensions(Size::new(s[0],s[1],s[2]));Ok(true)})
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_render_imageblock(p:*const NmbRenderPipeline,size:*const u64,out:*mut u64)->bool {
    guard(false,||{let s=render_slice(size,3)?;*get_mut(out)?=get(p)?.0.imageblock_memory_length_for_dimensions(Size::new(s[0],s[1],s[2])).map_err(e("render imageblock length"))?;Ok(true)})
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_compute_function_handle(p:*mut NmbComputePipeline,f:*mut NmbFunction)->*mut NmbFunctionHandle {
    guard(std::ptr::null_mut(),||Ok(get(p)?.0.function_handle(&get(f)?.0).map_err(e("compute function handle"))?
        .map(|v|boxed(NmbFunctionHandle(v))).unwrap_or(std::ptr::null_mut())))
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_compute_visible_table(p:*mut NmbComputePipeline,count:u64)->*mut NmbVisibleTable {
    guard(std::ptr::null_mut(),||Ok(boxed(NmbVisibleTable(get(p)?.0.new_visible_function_table(
        &VisibleFunctionTableDescriptor::new(count)).map_err(e("compute visible function table"))?))))
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_compute_add_functions(p:*mut NmbComputePipeline,functions:*const *mut NmbFunction,count:usize)->*mut NmbComputePipeline {
    guard(std::ptr::null_mut(),||{
        let functions=render_slice(functions,count)?.iter().map(|f|Ok(get(*f)?.0.clone())).collect::<Result<Vec<_>,String>>()?;
        Ok(boxed(NmbComputePipeline(get(p)?.0.new_compute_pipeline_state_with_additional_binary_functions(&functions).map_err(e("additional compute functions"))?)))
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_render_add_functions(p:*mut NmbRenderPipeline,vertex:*const *mut NmbFunction,nv:usize,fragment:*const *mut NmbFunction,nf:usize,tile:*const *mut NmbFunction,nt:usize)->*mut NmbRenderPipeline {
    guard(std::ptr::null_mut(),||{
        let collect=|values:*const *mut NmbFunction,count:usize|render_slice(values,count)?.iter().map(|f|Ok(get(*f)?.0.clone())).collect::<Result<Vec<_>,String>>();
        let mut d=RenderPipelineFunctionsDescriptor::default();
        d.vertex_additional_binary_functions=collect(vertex,nv)?;
        d.fragment_additional_binary_functions=collect(fragment,nf)?;
        d.tile_additional_binary_functions=collect(tile,nt)?;
        Ok(boxed(NmbRenderPipeline(get(p)?.0.new_render_pipeline_state_with_additional_binary_functions(&d).map_err(e("additional render functions"))?)))
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_argument_encoder_function(p:*mut NmbFunction,index:u64)->*mut NmbArgumentEncoder {
    guard(std::ptr::null_mut(),||Ok(boxed(NmbArgumentEncoder(get(p)?.0.new_argument_encoder_with_buffer_index(render_index(index)?).map_err(e("function argument encoder"))?))))
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_argument_encoder_descriptors(p:*mut NmbDevice,input:*const NmbCoverageArgumentDescriptor,count:usize)->*mut NmbArgumentEncoder {
    guard(std::ptr::null_mut(),||{
        let args=render_slice(input,count)?.iter().map(|v|{
            let mut d=ArgumentDescriptor::new(raw::<DataType>(v.ty,"argument type")?,render_index(v.index)?);
            d.array_length=render_index(v.array_length)?;
            d.access=raw::<BindingAccess>(v.access,"argument access")?;
            d.texture_type=raw::<TextureType>(v.texture_type,"argument texture type")?;
            d.constant_block_alignment=render_index(v.constant_alignment)?;Ok(d)
        }).collect::<Result<Vec<_>,String>>()?;
        Ok(boxed(NmbArgumentEncoder(get(p)?.0.new_argument_encoder_with_arguments(&args).map_err(e("argument encoder"))?)))
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_argument_encoder_nested(p:*mut NmbArgumentEncoder,index:u64)->*mut NmbArgumentEncoder {
    guard(std::ptr::null_mut(),||Ok(boxed(NmbArgumentEncoder(get(p)?.0.new_argument_encoder_for_buffer_at_index(render_index(index)?).map_err(e("nested argument encoder"))?))))
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_argument_encoder_release(p:*mut NmbArgumentEncoder){release(p)}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_argument_encoder_length(p:*const NmbArgumentEncoder)->u64 {guard(0,||Ok(get(p)?.0.encoded_length()))}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_argument_encoder_alignment(p:*const NmbArgumentEncoder)->u64 {guard(0,||Ok(get(p)?.0.alignment()))}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_argument_encoder_target(p:*mut NmbArgumentEncoder,buffer:*mut NmbBuffer,offset:u64,element:u64)->bool {
    guard(false,||{get_mut(p)?.0.set_argument_buffer_start_offset_array_element(optional(buffer)?.map(|v|&v.0),offset,element).map_err(e("argument buffer target"))?;Ok(true)})
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_argument_encoder_bind(p:*mut NmbArgumentEncoder,kind:u32,values:*const *mut c_void,offsets:*const u64,count:usize,first:u64)->bool {
    guard(false,||{
        let enc=&get(p)?.0;let first=render_binding_first(first,count)?;
        macro_rules! objects {($ty:ty)=>{render_slice(values as *const *mut $ty,count)?.iter().map(|v|optional(*v).map(|v|v.map(|v|&v.0))).collect::<Result<Vec<_>,String>>()?}}
        match kind {
            0=>enc.set_buffers(&objects!(NmbBuffer),render_slice(offsets,count)?,first),
            1=>enc.set_textures(&objects!(NmbTexture),first),
            2=>enc.set_sampler_states(&objects!(NmbSampler),first),
            3=>enc.set_compute_pipeline_states(&objects!(NmbComputePipeline),first),
            4=>enc.set_render_pipeline_states(&objects!(NmbRenderPipeline),first),
            5=>enc.set_indirect_command_buffers(&objects!(NmbIndirectCommandBuffer),first),
            6=>enc.set_visible_function_tables(&objects!(NmbVisibleTable),first),
            _=>return Err("argument kind is not supported by this backend".into()),
        }.map_err(e("argument resource binding"))?;Ok(true)
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_argument_encoder_constant(p:*mut NmbArgumentEncoder,index:u64)->*mut c_void {
    guard(std::ptr::null_mut(),||Ok(get(p)?.0.constant_data(render_index(index)?).map_err(e("argument constant data"))?.as_ptr().cast()))
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_command_kernel_time(p:*const NmbCommandBuffer,end:bool)->f64 {
    guard(0.0,||Ok(if end {get(p)?.0.kernel_end_time()}else{get(p)?.0.kernel_start_time()}))
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_queue_new_count(p:*mut NmbDevice,count:u64)->*mut NmbQueue {
    guard(std::ptr::null_mut(),||Ok(boxed(NmbQueue(get(p)?.0.new_command_queue_with_max_command_buffer_count(usize::try_from(count).map_err(e("queue count"))?).map_err(e("queue max command buffer count"))?))))
}
