// Best-effort grouping for CPU-accessible quad inputs. Stale input affects selection only;
// the unchanged GMEM eligibility gate still governs rendering correctness.
static uint64_t quadClass053(const Program&p,const Draw&d,const Bindings&vs){
 if(d.indirect||!d.indexBuffer||d.vertexCount!=6||d.instanceCount!=1||d.primitive!=Primitive::kTriangle||d.indexBuffer->gpuOnly())return 0;
 const auto&a=p.vertexDescriptor.attributes[0];if(a.format!=VertexFormat::kFloat4||a.bufferIndex>=vs.buffers.size()||a.bufferIndex>=kMaxVertexBuffers)return 0;
 const auto&l=p.vertexDescriptor.layouts[a.bufferIndex];const auto&b=vs.buffers[a.bufferIndex];
 if(l.step!=VertexStep::kPerVertex||l.stepRate!=1||!b.buffer||b.buffer->gpuOnly()||b.offset>b.buffer->length()||a.offset>b.buffer->length()-b.offset)return 0;
 return quad053::classify({b.buffer->contents(),b.buffer->length()},b.offset+a.offset,l.stride,{d.indexBuffer->contents(),d.indexBuffer->length()},d.indexOffset,d.indexType,d.baseVertex,d.viewport.width,d.viewport.height);
}
