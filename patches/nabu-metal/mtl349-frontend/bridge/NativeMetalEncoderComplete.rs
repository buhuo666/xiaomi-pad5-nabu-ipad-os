// SPDX-License-Identifier: MIT
// Uses the retained production runtime; ownership is carried by its recorded
// commands and by the frontend's resource-owner set until real completion.
#[unsafe(no_mangle)]
pub extern "C" fn nmb_compute_samplers(enc:*mut NmbEncoder, handles:*const *mut NmbSampler,
    mins:*const f32,maxs:*const f32,count:usize,first:u64)->bool {
    guard(false,||{
        let values=render_slice(handles,count)?.iter().map(|h|optional(*h).map(|s|s.map(|s|&s.0))).collect::<Result<Vec<_>,_>>()?;
        let first=render_binding_first(first,count)?;let clamps=render_clamps(mins,maxs,count)?;
        match clamps {Some((lo,hi))=>compute(enc)?.set_sampler_states_with_lod_clamps(&values,lo,hi,first),None=>compute(enc)?.set_sampler_states(&values,first)}.map_err(e("compute sampler states"))?;Ok(true)
    })
}
fn encoder_region(values:*const u64)->Result<Region,String>{
    let v=render_slice(values,6)?;Ok(Region { origin: Origin::new(v[0],v[1],v[2]), size: Size::new(v[3],v[4],v[5]) })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_compute_region(enc:*mut NmbEncoder,values:*const u64)->bool{guard(false,||{compute(enc)?.set_stage_in_region(encoder_region(values)?).map_err(e("compute stage-in region"))?;Ok(true)})}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_compute_region_indirect(enc:*mut NmbEncoder,b:*mut NmbBuffer,off:u64)->bool{guard(false,||{compute(enc)?.set_stage_in_region_indirect(&get(b)?.0,off).map_err(e("indirect stage-in region"))?;Ok(true)})}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_compute_imageblock(enc:*mut NmbEncoder,w:u64,h:u64)->bool{guard(false,||{compute(enc)?.set_imageblock_size(w,h).map_err(e("compute imageblock"))?;Ok(true)})}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_compute_dispatch_indirect(enc:*mut NmbEncoder,b:*mut NmbBuffer,off:u64,group:*const u64)->bool{guard(false,||{compute(enc)?.dispatch_threadgroups_indirect(&get(b)?.0,off,size(group)?).map_err(e("indirect compute dispatch"))?;Ok(true)})}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_compute_heaps(enc:*mut NmbEncoder,handles:*const *mut NmbHeap,count:usize)->bool{guard(false,||{let heaps=render_slice(handles,count)?.iter().map(|h|get(*h).map(|h|&h.0)).collect::<Result<Vec<_>,_>>()?;compute(enc)?.use_heaps(&heaps).map_err(e("compute heap residency"))?;Ok(true)})}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_compute_execute(enc:*mut NmbEncoder,icb:*mut NmbIndirectCommandBuffer,start:u64,count:u64,indirect:*mut NmbBuffer,off:u64)->bool{guard(false,||{let c=compute(enc)?;let b=&get(icb)?.0;if indirect.is_null(){c.execute_commands_in_buffer(b,indirect_range(start,count)?)}else{c.execute_commands_in_buffer_indirect(b,&get(indirect)?.0,off)}.map_err(e("compute indirect command execution"))?;Ok(true)})}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_tile_dimensions(enc:*mut NmbEncoder,w:*mut u64,h:*mut u64)->bool{guard(false,||{let r=render(enc)?;*get_mut(w)?=r.tile_width().map_err(e("tile width"))?;*get_mut(h)?=r.tile_height().map_err(e("tile height"))?;Ok(true)})}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_tile_dispatch(enc:*mut NmbEncoder,threads:*const u64,region:*const u64,has_array:bool,array:u64)->bool{guard(false,||{let r=render(enc)?;let t=size(threads)?;if region.is_null(){r.dispatch_threads_per_tile(t)}else{r.dispatch_threads_per_tile_in_region(t,encoder_region(region)?,if has_array{Some(render_index(array)?)}else{None})}.map_err(e("tile dispatch"))?;Ok(true)})}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_tile_memory(enc:*mut NmbEncoder,len:u64,off:u64,index:u64)->bool{guard(false,||{render(enc)?.set_threadgroup_memory_length(len,off,render_index(index)?).map_err(e("tile threadgroup memory"))?;Ok(true)})}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_object_memory(enc:*mut NmbEncoder,len:u64,index:u64)->bool{guard(false,||{render(enc)?.set_object_threadgroup_memory_length(render_index(len)?,render_index(index)?).map_err(e("object threadgroup memory"))?;Ok(true)})}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_render_mesh_draw(enc:*mut NmbEncoder,kind:u32,grid:*const u64,object:*const u64,mesh:*const u64,indirect:*mut NmbBuffer,off:u64)->bool{guard(false,||{let r=render(enc)?;let o=size(object)?;let m=size(mesh)?;match kind{0=>r.draw_mesh_threadgroups(size(grid)?,o,m),1=>r.draw_mesh_threads(size(grid)?,o,m),2=>r.draw_mesh_threadgroups_indirect(&get(indirect)?.0,off,o,m),_=>return Err("unknown mesh dispatch kind".into())}.map_err(e("mesh draw"))?;Ok(true)})}
fn encoder_blit_option(value:u64)->Result<BlitOption,String>{match value{0=>Ok(BlitOption::None),1=>Ok(BlitOption::DepthFromDepthStencil),2=>Ok(BlitOption::StencilFromDepthStencil),4=>Ok(BlitOption::RowLinearPVRTC),_=>Err(format!("unsupported blit option combination {value:#x}"))}}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_blit_buffer_texture_options(enc:*mut NmbEncoder,b:*mut NmbBuffer,off:u64,row:u64,image:u64,extent:*const u64,t:*mut NmbTexture,slice:u64,level:u64,pos:*const u64,options:u64)->bool{guard(false,||{blit(enc)?.copy_from_buffer_to_texture(&get(b)?.0,off,row,image,size(extent)?,&get(t)?.0,slice,level,origin(pos)?,encoder_blit_option(options)?).map_err(e("buffer to texture options"))?;Ok(true)})}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_blit_texture_buffer_options(enc:*mut NmbEncoder,t:*mut NmbTexture,slice:u64,level:u64,pos:*const u64,extent:*const u64,b:*mut NmbBuffer,off:u64,row:u64,image:u64,options:u64)->bool{guard(false,||{blit(enc)?.copy_from_texture_to_buffer(&get(t)?.0,slice,level,origin(pos)?,size(extent)?,&get(b)?.0,off,row,image,encoder_blit_option(options)?).map_err(e("texture to buffer options"))?;Ok(true)})}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_blit_texture_slices(enc:*mut NmbEncoder,s:*mut NmbTexture,ss:u64,sl:u64,d:*mut NmbTexture,ds:u64,dl:u64,slices:u64,levels:u64)->bool{guard(false,||{blit(enc)?.copy_texture_slices(&get(s)?.0,ss,sl,&get(d)?.0,ds,dl,slices,levels).map_err(e("texture slices"))?;Ok(true)})}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_blit_texture_sync(enc:*mut NmbEncoder,t:*mut NmbTexture,slice:u64,level:u64)->bool{guard(false,||{blit(enc)?.synchronize_texture(&get(t)?.0,slice,level).map_err(e("synchronize texture"))?;Ok(true)})}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_blit_icb(enc:*mut NmbEncoder,kind:u32,s:*mut NmbIndirectCommandBuffer,start:u64,count:u64,d:*mut NmbIndirectCommandBuffer,index:u64)->bool{guard(false,||{let b=blit(enc)?;let s=&get(s)?.0;let range=indirect_range(start,count)?;match kind{0=>b.copy_indirect_command_buffer(s,range,&get(d)?.0,index),1=>b.reset_commands_in_buffer(s,range),2=>b.optimize_indirect_command_buffer(s,range),_=>return Err("unknown ICB blit operation".into())}.map_err(e("indirect command buffer blit"))?;Ok(true)})}

fn resource_state<'a>(enc:*mut NmbEncoder)->Result<&'a mut metal2vulkan_runtime::ResourceStateCommandEncoder,String>{match get_mut(enc)?{NmbEncoder::ResourceState(r)=>Ok(r),_=>Err("expected resource state encoder".into())}}
fn mapping_mode(mode:u64)->Result<metal2vulkan::bind::TileMapping,String>{match mode{0=>Ok(metal2vulkan::bind::TileMapping::Map),1=>Ok(metal2vulkan::bind::TileMapping::Unmap),_=>Err(format!("invalid sparse mapping mode {mode}"))}}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_resource_encoder_new(cb:*mut NmbCommandBuffer)->*mut NmbEncoder{guard(std::ptr::null_mut(),||Ok(boxed(NmbEncoder::ResourceState(get(cb)?.0.resource_state_command_encoder().map_err(e("resource state encoder"))?))))}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_resource_mappings(enc:*mut NmbEncoder,t:*mut NmbTexture,mode:u64,regions:*const u64,levels:*const u64,slices:*const u64,count:usize)->bool{guard(false,||{
    let raw=render_slice(regions,count.checked_mul(6).ok_or("mapping region count overflow")?)?;
    let regions=raw.chunks_exact(6).map(|v|Region{origin:Origin::new(v[0],v[1],v[2]),size:Size::new(v[3],v[4],v[5])}).collect::<Vec<_>>();
    resource_state(enc)?.update_texture_mappings(&get(t)?.0,mapping_mode(mode)?,&regions,render_slice(levels,count)?,render_slice(slices,count)?).map_err(e("sparse mappings"))?;Ok(true)
})}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_resource_mapping_indirect(enc:*mut NmbEncoder,t:*mut NmbTexture,mode:u64,b:*mut NmbBuffer,off:u64)->bool{guard(false,||{resource_state(enc)?.update_texture_mapping_indirect(&get(t)?.0,mapping_mode(mode)?,&get(b)?.0,off).map_err(e("indirect sparse mapping"))?;Ok(true)})}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_resource_move(enc:*mut NmbEncoder,s:*mut NmbTexture,ss:u64,sl:u64,so:*const u64,extent:*const u64,d:*mut NmbTexture,ds:u64,dl:u64,pos:*const u64)->bool{guard(false,||{resource_state(enc)?.move_texture_mappings(&get(s)?.0,ss,sl,origin(so)?,size(extent)?,&get(d)?.0,ds,dl,origin(pos)?).map_err(e("move sparse mappings"))?;Ok(true)})}
