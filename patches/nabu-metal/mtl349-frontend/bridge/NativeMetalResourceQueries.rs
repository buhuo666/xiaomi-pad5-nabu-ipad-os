// SPDX-License-Identifier: MIT
use metal2vulkan::metal::{TextureSwizzle, TextureSwizzleChannels};

#[repr(C)]
pub struct NmbTextureDescriptorExtra {
 pub swizzle: [u64; 4],
 pub allow_gpu_optimized_contents: u64,
 pub compression_type: u64,
}
#[repr(C)]
pub struct NmbTextureQueries {
 pub options: u64, pub heap_offset: u64, pub allocated_size: u64, pub allocated_size_known: u64,
 pub parent_level: u64, pub parent_slice: u64,
 pub gpu_resource_id: u64, pub allow_gpu_optimized_contents: u64, pub is_sparse: u64,
 pub swizzle: [u64; 4],
 pub first_mipmap_in_tail: u64, pub tail_size_in_bytes: u64,
}
fn resource_swizzle(words: [u64;4]) -> Result<TextureSwizzleChannels,String> {
 Ok(TextureSwizzleChannels::new(raw::<TextureSwizzle>(words[0],"red swizzle")?,
  raw::<TextureSwizzle>(words[1],"green swizzle")?, raw::<TextureSwizzle>(words[2],"blue swizzle")?,
  raw::<TextureSwizzle>(words[3],"alpha swizzle")?))
}
fn texture_descriptor_extra(d: *const NmbTextureDescriptor, extra: *const NmbTextureDescriptorExtra) -> Result<TextureDescriptor,String> {
 let mut descriptor=texture_descriptor(d)?;
 let extra=get(extra)?;
 if extra.compression_type!=0 {return Err("Lossy Metal texture compression is not supported by this backend".into());}
 descriptor.swizzle=resource_swizzle(extra.swizzle)?;
 descriptor.allow_gpu_optimized_contents=extra.allow_gpu_optimized_contents!=0;
 Ok(descriptor)
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_texture_queries(texture:*const NmbTexture, out:*mut NmbTextureQueries)->bool {
 guard(false,|| {
  let t=&get(texture)?.0;let s=t.swizzle();let allocated=t.backing_allocation_size();
  *get_mut(out)?=NmbTextureQueries {
   options:t.resource_options().raw(),heap_offset:t.heap_offset(),
   allocated_size:allocated.unwrap_or(0),allocated_size_known:u64::from(allocated.is_some()),
   parent_level:t.parent_relative_level(),parent_slice:t.parent_relative_slice(),
   gpu_resource_id:t.gpu_resource_id().0,allow_gpu_optimized_contents:u64::from(t.allow_gpu_optimized_contents()),
   is_sparse:u64::from(t.is_sparse()),
   first_mipmap_in_tail:t.first_mipmap_in_tail().unwrap_or(0),tail_size_in_bytes:t.tail_size_in_bytes().unwrap_or(0),
   swizzle:[s.red.as_raw() as u64,s.green.as_raw() as u64,s.blue.as_raw() as u64,s.alpha.as_raw() as u64],
  };Ok(true)
 })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_buffer_resource_options(buffer:*const NmbBuffer)->u64 {guard(0,||Ok(get(buffer)?.0.resource_options().raw()))}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_heap_resource_options(heap:*const NmbHeap)->u64 {guard(0,||Ok(get(heap)?.0.resource_options().raw()))}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_sampler_resource_id(sampler:*const NmbSampler)->u64 {guard(0,||Ok(get(sampler)?.0.gpu_resource_id().0))}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn nmb_texture_new_view_swizzled(texture:*mut NmbTexture, format:u64, kind:u64,
 levels:*const u64,slices:*const u64,swizzle:*const u64)->*mut NmbTexture {
 guard(std::ptr::null_mut(),|| {
  if levels.is_null() || slices.is_null() || swizzle.is_null(){return Err("null view range/swizzle".into());}
  let (l,s,w)=unsafe {(std::slice::from_raw_parts(levels,2),std::slice::from_raw_parts(slices,2),std::slice::from_raw_parts(swizzle,4))};
  let l=l[0]..l[0].checked_add(l[1]).ok_or("level range overflow")?;
  let s=s[0]..s[0].checked_add(s[1]).ok_or("slice range overflow")?;
  let t=get(texture)?.0.new_texture_view_with_swizzle(raw::<PixelFormat>(format,"pixel format")?,
   raw::<TextureType>(kind,"texture type")?,l,s,resource_swizzle([w[0],w[1],w[2],w[3]])?).map_err(e("swizzled texture view"))?;
  Ok(boxed(NmbTexture(t)))
 })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_texture_new_with_extra(device: *mut NmbDevice, descriptor: *const NmbTextureDescriptor, extra: *const NmbTextureDescriptorExtra) -> *mut NmbTexture {
    guard(std::ptr::null_mut(), || {
        let descriptor = texture_descriptor_extra(descriptor, extra)?;
        Ok(boxed(NmbTexture(get(device)?.0.new_texture(&descriptor).map_err(e("texture"))?)))
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_texture_new_on_buffer_with_extra(buffer: *mut NmbBuffer, descriptor: *const NmbTextureDescriptor, extra: *const NmbTextureDescriptorExtra, offset: u64,
                                            bytes_per_row: u64, iosurface: bool) -> *mut NmbTexture {
    guard(std::ptr::null_mut(), || {
        let descriptor = texture_descriptor_extra(descriptor, extra)?;
        let buffer = &get(buffer)?.0;
        let texture = if iosurface {
            buffer.new_texture_with_iosurface_plane(&descriptor, IoSurfacePlane::new(offset, bytes_per_row, false))
        } else {
            buffer.new_texture(&descriptor, offset, bytes_per_row)
        };
        Ok(boxed(NmbTexture(texture.map_err(e("texture over buffer"))?)))
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_texture_new_on_surface_with_extra(buffer: *mut NmbBuffer, descriptor: *const NmbTextureDescriptor, extra: *const NmbTextureDescriptorExtra, offset: u64,
                                             bytes_per_row: u64, pixel_format: u32, plane: u64, width: u64, height: u64,
                                             chroma_offset: u64, chroma_bytes_per_row: u64) -> *mut NmbTexture {
    guard(std::ptr::null_mut(), || {
        let descriptor = texture_descriptor_extra(descriptor, extra)?;
        let buffer = &get(buffer)?.0;
        let mut surface = IoSurfacePlane::new(offset, bytes_per_row, true);
        if chroma_bytes_per_row != 0 {
            surface = surface.with_ycbcr(IoSurfaceYCbCr::new(pixel_format, plane, [width, height], chroma_offset, chroma_bytes_per_row));
        }
        let texture = buffer.new_texture_with_iosurface_plane(&descriptor, surface);
        Ok(boxed(NmbTexture(texture.map_err(e("texture over surface"))?)))
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_texture_new_linear_with_extra(buffer: *mut NmbBuffer, descriptor: *const NmbTextureDescriptor, extra: *const NmbTextureDescriptorExtra, offset: u64, bytes_per_row: u64,
                                         bytes_per_image: u64) -> *mut NmbTexture {
    guard(std::ptr::null_mut(), || {
        let descriptor = texture_descriptor_extra(descriptor, extra)?;
        let texture = get(buffer)?.0.new_linear_texture(&descriptor, offset, bytes_per_row, bytes_per_image);
        Ok(boxed(NmbTexture(texture.map_err(e("linear texture"))?)))
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_heap_new_texture_with_extra(heap: *const NmbHeap, descriptor: *const NmbTextureDescriptor, extra: *const NmbTextureDescriptorExtra, offset: u64) -> *mut NmbTexture {
    guard(std::ptr::null_mut(), || {
        let heap = &get(heap)?.0;
        let descriptor = texture_descriptor_extra(descriptor, extra)?;
        let texture = if offset == u64::MAX { heap.new_texture(&descriptor) } else { heap.new_texture_at_offset(&descriptor, offset) };
        Ok(boxed(NmbTexture(texture.map_err(e("heap texture"))?)))
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_device_heap_texture_size_and_align_with_extra(device: *const NmbDevice, descriptor: *const NmbTextureDescriptor, extra: *const NmbTextureDescriptorExtra, out: *mut u64) -> bool {
    guard(false, || {
        if out.is_null() {
            return Err("null heap size result".into());
        }

        let descriptor = texture_descriptor_extra(descriptor, extra)?;
        let answer = get(device)?.0.heap_texture_size_and_align(&descriptor).map_err(e("heap texture size"))?;

        // SAFETY: the C ABI requires two writable words.
        let out = unsafe { std::slice::from_raw_parts_mut(out, 2) };
        (out[0], out[1]) = (answer.size, answer.align);

        Ok(true)
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_heap_new_with_page(device:*mut NmbDevice,kind:u64,size:u64,opts:u64,page:u64)->*mut NmbHeap {
 guard(std::ptr::null_mut(),|| {
  let kind=HeapType::from_raw(kind).map_err(e("heap type"))?;
  let mut descriptor=HeapDescriptor::new(kind,size,options(opts)?);
  if kind==HeapType::Sparse {descriptor=descriptor.with_sparse_page_size(metal2vulkan_runtime::SparsePageSize::from_raw(page).map_err(e("sparse page"))?);}
  Ok(boxed(NmbHeap(get(device)?.0.new_heap(&descriptor).map_err(e("heap"))?)))
 })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_device_sparse_tile_size(device:*const NmbDevice,kind:u64,format:u64,samples:u64,page:u64,out:*mut u64)->bool {
 guard(false,|| {
  if out.is_null(){return Err("null sparse tile result".into());}
  let page=metal2vulkan_runtime::SparsePageSize::from_raw(page).map_err(e("sparse page"))?;
  let size=get(device)?.0.sparse_tile_size_for_page(raw::<TextureType>(kind,"texture type")?,raw::<PixelFormat>(format,"pixel format")?,samples,page);
  unsafe {std::slice::from_raw_parts_mut(out,3).copy_from_slice(&[size.width,size.height,size.depth]);}
  Ok(true)
 })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_device_sparse_page_bytes(device:*const NmbDevice,page:u64)->u64 {
 guard(0,||Ok(get(device)?.0.sparse_tile_size_in_bytes_for_page(metal2vulkan_runtime::SparsePageSize::from_raw(page).map_err(e("sparse page"))?)))
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn nmb_device_convert_sparse_regions(device:*const NmbDevice,input:*const u64,output:*mut u64,tile:*const u64,count:u64,mode:u64,to_tiles:bool)->bool {
 guard(false,|| {
  let count=usize::try_from(count).map_err(e("sparse region count"))?;
  if count==0{return Ok(true);}
  if input.is_null() || output.is_null() || tile.is_null(){return Err("null sparse region array".into());}
  let words=count.checked_mul(6).ok_or("sparse region count overflow")?;
  let raw=unsafe {std::slice::from_raw_parts(input,words)};
  let tile=unsafe {std::slice::from_raw_parts(tile,3)};
  let input:Vec<_>=raw.chunks_exact(6).map(|r|Region::new_3d(r[0],r[1],r[2],r[3],r[4],r[5])).collect();
  let tile=Size::new(tile[0],tile[1],tile[2]);
  let d=&get(device)?.0;
  let regions=if to_tiles {
   // Preserve the output for a zero tile axis, without reading uninitialized output memory.
   if tile.width==0 || tile.height==0 || tile.depth==0{return Ok(true);}
   let mut result=vec![Region::new_3d(0,0,0,0,0,0);count];
   d.convert_sparse_pixel_regions(&input,&mut result,tile,metal2vulkan_runtime::SparseTextureRegionAlignmentMode::from_raw(mode).map_err(e("sparse alignment"))?).map_err(e("sparse region conversion"))?;result
  } else {d.convert_sparse_tile_regions(&input,tile)};
  let out=unsafe {std::slice::from_raw_parts_mut(output,words)};
  for (r,words) in regions.iter().zip(out.chunks_exact_mut(6)){words.copy_from_slice(&[r.origin.x,r.origin.y,r.origin.z,r.size.width,r.size.height,r.size.depth]);}
  Ok(true)
 })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_device_current_resource_bytes(device:*const NmbDevice)->u64 {
 guard(0,||Ok(get(device)?.0.current_resource_allocation_size()))
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_device_resource_capability(device:*const NmbDevice,query:u32)->u64 {
 guard(0,|| {
  let d=&get(device)?.0;
  if query==0 {
   let l=&d.properties().description.limits;
   return Ok(u64::from(l.max_descriptor_set_update_after_bind_samplers.min(l.max_per_stage_descriptor_update_after_bind_samplers)));
  }
  if query==1{return Ok(u64::from(d.supports_float32_msaa()));}
  let row=match query {
   2=>FeatureRow::QueryTextureLod,3=>FeatureRow::BcPixelFormats,4=>FeatureRow::BarycentricCoordinates,
   5=>FeatureRow::ComputeDynamicLibraries,6=>FeatureRow::RenderDynamicLibraries,
   7=>FeatureRow::FunctionPointersCompute,8=>FeatureRow::FunctionPointersRender,
   _=>return Err(format!("Unknown resource capability {query}")),
  };
  Ok(u64::from(d.family_rows(GpuFamily::Apple9).iter().any(|a|a.row==FamilyRow::Feature(row) && a.state==RowState::Exact)))
 })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_device_default_sample_positions(device:*const NmbDevice,out:*mut f32,count:u64)->bool {
 guard(false,|| {
  let d=&get(device)?.0;
  if out.is_null(){return Err("Null sample positions".into());}
  if !d.uses_standard_sample_locations(){return Err("Backend does not expose standard sample positions".into());}
  if !d.properties().supports_texture_sample_count(count).map_err(e("sample count"))? {return Err(format!("Unsupported sample count {count}"));}
  let points:&[f32]=match count {
   1=>&[0.5,0.5],2=>&[0.75,0.75,0.25,0.25],4=>&[0.375,0.125,0.875,0.375,0.125,0.625,0.625,0.875],
   _=>return Err(format!("Unsupported default sample count {count}")),
  };
  unsafe {std::slice::from_raw_parts_mut(out,points.len()).copy_from_slice(points);}
  Ok(true)
 })
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_sampler_new_with_arguments(device: *mut NmbDevice, descriptor: *const NmbSamplerDescriptor, support_arguments: bool) -> *mut NmbSampler {
    guard(std::ptr::null_mut(), || {
        let d = get(descriptor)?;
        let mut out = SamplerDescriptor::new();
        out.min_filter = raw::<SamplerMinMagFilter>(d.min_filter, "min filter")?;
        out.mag_filter = raw::<SamplerMinMagFilter>(d.mag_filter, "mag filter")?;
        out.mip_filter = raw::<SamplerMipFilter>(d.mip_filter, "mip filter")?;
        out.s_address_mode = raw::<SamplerAddressMode>(d.s_address, "address mode")?;
        out.t_address_mode = raw::<SamplerAddressMode>(d.t_address, "address mode")?;
        out.r_address_mode = raw::<SamplerAddressMode>(d.r_address, "address mode")?;
        out.border_color = raw::<SamplerBorderColor>(d.border_color, "border color")?;
        out.normalized_coordinates = d.normalized != 0;
        out.max_anisotropy = d.max_anisotropy.max(1) as u32;
        out.compare_function = raw::<CompareFunction>(d.compare, "compare function")?;
        out.lod_average = d.lod_average != 0;
        out.lod_min_clamp = d.lod_min;
        out.lod_max_clamp = d.lod_max;
        let mut options=metal2vulkan_runtime::SamplerStateOptions::default();
        options.support_argument_buffers=support_arguments;
        Ok(boxed(NmbSampler(get(device)?.0.new_sampler_state_with_options(&out,options).map_err(e("sampler"))?)))
    })
}

