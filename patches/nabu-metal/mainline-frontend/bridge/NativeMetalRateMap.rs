// SPDX-License-Identifier: MIT
#[repr(C)]
pub struct NmbRateLayer {
    horizontal: *const f32,
    vertical: *const f32,
    horizontal_count: usize,
    vertical_count: usize,
}
pub struct NmbRateMap(metal2vulkan_runtime::RasterizationRateMap);

fn rate_samples(pointer: *const f32, count: usize) -> Result<Vec<f32>,String> {
    if count==0 { return Ok(Vec::new()); }
    if pointer.is_null() { return Err("missing rate-map samples".into()); }
    // SAFETY: the synchronous C ABI call supplies count readable samples.
    Ok(unsafe {std::slice::from_raw_parts(pointer,count)}.to_vec())
}

#[unsafe(no_mangle)]
pub extern "C" fn nmb_rate_map_new(device: *mut NmbDevice,width:u64,height:u64,
    layers:*const NmbRateLayer,count:usize,label:*const c_char)->*mut NmbRateMap {
    guard(std::ptr::null_mut(),|| {
        let width=u32::try_from(width).map_err(e("rate-map width"))?;
        let height=u32::try_from(height).map_err(e("rate-map height"))?;
        let mut descriptor=metal2vulkan::bind::RateMapDescriptor::new([width,height]);
        if count>0 {
            if layers.is_null() {return Err("missing rate-map layers".into());}
            // SAFETY: the C ABI caller supplies count readable layer records.
            for layer in unsafe {std::slice::from_raw_parts(layers,count)} {
                descriptor.layers.push(metal2vulkan::bind::RateMapLayerDescriptor::new(
                    rate_samples(layer.horizontal,layer.horizontal_count)?,
                    rate_samples(layer.vertical,layer.vertical_count)?));
            }
        }
        if !label.is_null() {
            // SAFETY: a nonnull label is the caller's null-terminated UTF-8 string.
            descriptor.label=Some(unsafe {CStr::from_ptr(label)}.to_string_lossy().into_owned());
        }
        Ok(boxed(NmbRateMap(get(device)?.0.new_rasterization_rate_map(&descriptor).map_err(e("rate map"))?)))
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_rate_map_release(map:*mut NmbRateMap) {release(map);}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_rate_map_query(map:*const NmbRateMap,kind:u32,layer:u64,out:*mut [u64;3])->bool {
    guard(false,|| {
        let map=&get(map)?.0;
        let size=match kind {
            0=>map.screen_size(), 1=>map.physical_granularity(),
            2=>Size::new(map.layer_count(),0,0),
            3=>{let value=map.parameter_buffer_size_and_align();Size::new(value.size,value.align,0)},
            4=>map.physical_size_for_layer(layer),
            _=>return Err("unknown rate-map query".into()),
        };
        *get_mut(out)?=[size.width,size.height,size.depth];Ok(true)
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_rate_map_coordinates(map:*const NmbRateMap,to_physical:bool,
    input:*const [f32;2],layer:u64,out:*mut [f32;2])->bool {
    guard(false,|| {
        let input=get(input)?;let point=metal2vulkan_runtime::Coordinate2D::new(input[0],input[1]);
        let map=&get(map)?.0;
        let result=if to_physical {map.map_screen_to_physical_coordinates(point,layer)}
                   else {map.map_physical_to_screen_coordinates(point,layer)}.map_err(e("rate-map coordinates"))?;
        *get_mut(out)?=[result.x,result.y];Ok(true)
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_rate_map_copy(map:*const NmbRateMap,buffer:*mut NmbBuffer,offset:u64)->bool {
    guard(false,|| {
        get(map)?.0.copy_parameter_data_to_buffer(&get(buffer)?.0,offset).map_err(e("rate-map parameters"))?;
        Ok(true)
    })
}
