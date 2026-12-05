// Native iPadOS 16.5 _MTLDevice.limits layout, recovered from original getters.
// Populate only fields for which the existing runtime has an actual answer.
struct NabuNativeLimitField {const char *selector;unsigned offset,bytes;};
static const NabuNativeLimitField nabuNativeLimitFields[]={
 {"maxFramebufferStorageBits",0x0,4},
 {"maxTileBuffers",0xc,4},
 {"maxTileTextures",0x10,4},
 {"maxTileSamplers",0x14,4},
 {"maxTileInlineDataSize",0x18,4},
 {"minTilePixels",0x1c,4},
 {"maxColorAttachments",0x20,4},
 {"maxVertexAttributes",0x24,4},
 {"maxVertexBuffers",0x28,4},
 {"maxVertexTextures",0x2c,4},
 {"maxVertexSamplers",0x30,4},
 {"maxVertexInlineDataSize",0x34,4},
 {"maxInterpolants",0x38,4},
 {"maxFragmentBuffers",0x3c,4},
 {"maxFragmentTextures",0x40,4},
 {"maxFragmentSamplers",0x44,4},
 {"maxFragmentInlineDataSize",0x48,4},
 {"maxComputeBuffers",0x4c,4},
 {"maxComputeTextures",0x50,4},
 {"maxComputeSamplers",0x54,4},
 {"maxComputeInlineDataSize",0x58,4},
 {"maxComputeLocalMemorySizes",0x5c,4},
 {"maxTotalComputeThreadsPerThreadgroup",0x60,4},
 {"maxComputeThreadgroupMemory",0x64,4},
 {"maxVisibilityQueryOffset",0x70,4},
 {"minConstantBufferAlignmentBytes",0x78,4},
 {"minBufferNoCopyAlignmentBytes",0x7c,4},
 {"maxTextureWidth1D",0x80,4},
 {"maxTextureWidth2D",0x84,4},
 {"maxTextureHeight2D",0x88,4},
 {"supportsNonPrivateDepthStencilTextures",0x88,4},
 {"maxTextureWidth3D",0x8c,4},
 {"maxTextureHeight3D",0x90,4},
 {"maxTextureDepth3D",0x94,4},
 {"maxTextureDimensionCube",0x98,4},
 {"maxTextureLayers",0x9c,4},
 {"linearTextureAlignmentBytes",0xa0,4},
 {"iosurfaceTextureAlignmentBytes",0xa4,4},
 {"iosurfaceReadOnlyTextureAlignmentBytes",0xa8,4},
 {"deviceLinearTextureAlignmentBytes",0xac,4},
 {"deviceLinearReadOnlyTextureAlignmentBytes",0xb0,4},
 {"maxFunctionConstantIndices",0xb4,4},
 {"maxComputeThreadgroupMemoryAlignmentBytes",0xb8,4},
 {"maxInterpolatedComponents",0xbc,4},
 {"maxTessellationFactor",0xc0,4},
 {"maxIndirectBuffers",0xc4,4},
 {"maxIndirectTextures",0xc8,4},
 {"maxIndirectSamplers",0xcc,4},
 {"maxIndirectSamplersPerDevice",0xd0,4},
 {"maxFenceInstances",0xd4,4},
 {"maxViewportCount",0xd8,4},
 {"maxCustomSamplePositions",0xdc,4},
 {"maxVertexAmplificationFactor",0xe0,4},
 {"maxVertexAmplificationCount",0xe4,4},
 {"maxTextureBufferWidth",0xe8,4},
 {"maxComputeAttributes",0xec,4},
 {"maxIOCommandsInFlight",0xf0,4},
 {"maxPredicatedNestingDepth",0xf4,4},
 {"maxConstantBufferArguments",0xf8,4},
};
static void nabuInitializeNativeLimits(id device){
 Method method=class_getInstanceMethod(objc_getClass("_MTLDevice"),sel_registerName("limits"));
 auto native=(const void *(*)(id,SEL))method_getImplementation(method);
 uint8_t *limits=(uint8_t *)native(device,sel_registerName("limits"));
 unsigned populated=0;
 for(const auto &field:nabuNativeLimitFields){uint64_t value=0;
  if(nmb_device_answer(gDevice,nabuNativeDeviceQuery(field.selector),0,&value)){
   if(field.bytes==4){if(value>UINT32_MAX)continue;uint32_t v=(uint32_t)value;memcpy(limits+field.offset,&v,4);}
   else memcpy(limits+field.offset,&value,8);
   populated++;
  }
 }
 NBLOG(@"native-metal: native limits initialized from runtime fields=%u",populated);
}
