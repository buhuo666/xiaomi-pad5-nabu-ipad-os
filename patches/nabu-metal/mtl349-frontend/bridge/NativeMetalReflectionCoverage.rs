// SPDX-License-Identifier: MIT
// Lossless metadata transport for the runtime's typed Metal reflection tree.
use metal2vulkan::reflection::{Binding,StructType,ArrayType,PointerType,TextureReferenceType};
pub struct NmbReflectedBufferBinding(metal2vulkan::reflection::BufferBinding);
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_buffer_binding(p:*const c_void,kind:u32,stage:u32,index:usize)->*mut NmbReflectedBufferBinding {
    guard(std::ptr::null_mut(),||{
        let bindings=match kind {
            0=>get(p.cast::<NmbComputePipeline>())?.0.compiled_reflection().map_err(e("compute binding"))?.bindings().to_vec(),
            1=>{let r=get(p.cast::<NmbRenderPipeline>())?.0.compiled_reflection().map_err(e("render binding"))?;
                match stage{0=>r.vertex_bindings(),1=>r.fragment_bindings(),2=>r.tile_bindings(),3=>r.object_bindings(),4=>r.mesh_bindings(),_=>return Err("unknown binding stage".into())}.to_vec()},
            2=>{let f=get(p.cast::<NmbFunction>())?;
                ComputePipelineDescriptor::new(StageSource::Function(f.0.function_descriptor()))
                    .reflection(&metal2vulkan::Budget::standard()).map_err(e("specialized binding"))?.bindings().to_vec()},
            _=>return Err("unknown reflection object kind".into()),
        };
        let binding=bindings.get(index).and_then(|b|b.buffer()).ok_or("reflection entry is not a buffer binding")?;
        Ok(boxed(NmbReflectedBufferBinding(binding.clone())))
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_buffer_binding_release(p:*mut NmbReflectedBufferBinding){release(p)}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_argument_encoder_binding(device:*mut NmbDevice,binding:*const NmbReflectedBufferBinding)->*mut NmbArgumentEncoder {
    guard(std::ptr::null_mut(),||Ok(boxed(NmbArgumentEncoder(get(device)?.0
        .new_argument_encoder_with_buffer_binding(&get(binding)?.0).map_err(e("reflected argument encoder"))?))))
}
fn coverage_json_string(value:&str)->String {
    let mut out=String::from("\"");
    for c in value.chars(){match c {
        '"'=>out.push_str("\\\""),'\\'=>out.push_str("\\\\"),
        '\n'=>out.push_str("\\n"),'\r'=>out.push_str("\\r"),'\t'=>out.push_str("\\t"),
        c if c<'\u{20}'=>out.push_str(&format!("\\u{:04x}",c as u32)),c=>out.push(c),
    }}out.push('"');out
}
fn coverage_json_object(fields:Vec<(&str,String)>)->String {
    format!("{{{}}}",fields.iter().map(|(k,v)|format!("{}:{}",coverage_json_string(k),v)).collect::<Vec<_>>().join(","))
}
fn coverage_json_optional<T>(value:Option<&T>,f:impl FnOnce(&T)->String)->String {
    value.map(f).unwrap_or_else(||"null".into())
}
fn coverage_reflect_texture(v:&TextureReferenceType)->String {
    coverage_json_object(vec![("textureDataType",v.texture_data_type().as_raw().to_string()),
        ("textureType",v.texture_type().as_raw().to_string()),("access",v.access().as_raw().to_string()),
        ("isDepthTexture",v.is_depth_texture().to_string())])
}
fn coverage_reflect_pointer(v:&PointerType)->String {
    coverage_json_object(vec![("elementType",v.element_type().as_raw().to_string()),
        ("access",v.access().as_raw().to_string()),("alignment",v.alignment().to_string()),
        ("dataSize",v.data_size().to_string()),("elementIsArgumentBuffer",v.element_is_argument_buffer().to_string()),
        ("elementStructType",coverage_json_optional(v.element_struct_type(),coverage_reflect_struct)),
        ("elementArrayType",coverage_json_optional(v.element_array_type(),coverage_reflect_array))])
}
fn coverage_reflect_array(v:&ArrayType)->String {
    coverage_json_object(vec![("elementType",v.element_type().as_raw().to_string()),
        ("arrayLength",v.array_length().to_string()),("stride",v.stride().to_string()),
        ("argumentIndexStride",v.argument_index_stride().to_string()),
        ("elementStructType",coverage_json_optional(v.element_struct_type(),coverage_reflect_struct)),
        ("elementArrayType",coverage_json_optional(v.element_array_type(),coverage_reflect_array)),
        ("elementPointerType",coverage_json_optional(v.element_pointer_type(),coverage_reflect_pointer)),
        ("elementTextureReferenceType",coverage_json_optional(v.element_texture_reference_type(),coverage_reflect_texture))])
}
fn coverage_reflect_struct(v:&StructType)->String {
    let members=v.members().iter().map(|m|coverage_json_object(vec![("name",coverage_json_string(m.name())),
        ("offset",m.offset().to_string()),("dataType",m.data_type().as_raw().to_string()),
        ("argumentIndex",m.argument_index().to_string()),
        ("structType",coverage_json_optional(m.struct_type(),coverage_reflect_struct)),
        ("arrayType",coverage_json_optional(m.array_type(),coverage_reflect_array)),
        ("pointerType",coverage_json_optional(m.pointer_type(),coverage_reflect_pointer)),
        ("textureReferenceType",coverage_json_optional(m.texture_reference_type(),coverage_reflect_texture))])).collect::<Vec<_>>();
    coverage_json_object(vec![("members",format!("[{}]",members.join(",")))])
}
fn coverage_reflect_binding(v:&Binding)->String {
    let mut fields=vec![("name",coverage_json_string(v.name())),("type",v.binding_type().as_raw().to_string()),
        ("access",v.access().as_raw().to_string()),("index",v.index().to_string()),
        ("isUsed",v.is_used().to_string()),("isArgument",v.is_argument().to_string())];
    if let Some(b)=v.buffer(){fields.extend([
        ("bufferAlignment",b.buffer_alignment().to_string()),("bufferDataSize",b.buffer_data_size().to_string()),
        ("bufferDataType",b.buffer_data_type().as_raw().to_string()),
        ("bufferStructType",coverage_json_optional(b.buffer_struct_type(),coverage_reflect_struct)),
        ("bufferPointerType",coverage_json_optional(b.buffer_pointer_type(),coverage_reflect_pointer))]);}
    if let Some(t)=v.threadgroup(){fields.extend([("threadgroupMemoryAlignment",t.threadgroup_memory_alignment().to_string()),
        ("threadgroupMemoryDataSize",t.threadgroup_memory_data_size().to_string())]);}
    if let Some(t)=v.texture(){fields.extend([("textureType",t.texture_type().as_raw().to_string()),
        ("textureDataType",t.texture_data_type().as_raw().to_string()),("isDepthTexture",t.is_depth_texture().to_string()),
        ("arrayLength",t.array_length().to_string())]);}
    if let Some(o)=v.object_payload(){fields.extend([("objectPayloadAlignment",o.object_payload_alignment().to_string()),
        ("objectPayloadDataSize",o.object_payload_data_size().to_string())]);}
    coverage_json_object(fields)
}
fn coverage_reflect_bindings(v:&[Binding])->String {
    format!("[{}]",v.iter().map(coverage_reflect_binding).collect::<Vec<_>>().join(","))
}
#[unsafe(no_mangle)]
pub extern "C" fn nmb_coverage_reflection(p:*const c_void,kind:u32,out:*mut c_char,size:usize)->usize {
    guard(usize::MAX,||{
        let text=match kind {
            0=>{let r=get(p.cast::<NmbComputePipeline>())?.0.compiled_reflection().map_err(e("compute reflection"))?;
                coverage_json_object(vec![("compute",coverage_reflect_bindings(r.bindings()))])},
            1=>{let r=get(p.cast::<NmbRenderPipeline>())?.0.compiled_reflection().map_err(e("render reflection"))?;
                coverage_json_object(vec![("vertex",coverage_reflect_bindings(r.vertex_bindings())),
                    ("fragment",coverage_reflect_bindings(r.fragment_bindings())),("tile",coverage_reflect_bindings(r.tile_bindings())),
                    ("object",coverage_reflect_bindings(r.object_bindings())),("mesh",coverage_reflect_bindings(r.mesh_bindings()))])},
            2=>{let f=get(p.cast::<NmbFunction>())?;
                // This descriptor's reflection() derives bindings from the specialized
                // StageSource only; it does not create a compute pipeline or require a
                // kernel stage. Unlike library RFLT this includes function constants.
                let descriptor=ComputePipelineDescriptor::new(StageSource::Function(f.0.function_descriptor()));
                let r=descriptor.reflection(&metal2vulkan::Budget::standard()).map_err(e("specialized argument reflection"))?;
                coverage_json_object(vec![("function",coverage_reflect_bindings(r.bindings()))])},
            _=>return Err("unknown reflection object kind".into()),
        };Ok(copy_out(&text,out,size))
    })
}
