// Shared by the playback adapter and the isolated discovery-route probe.
static BOOL nabuBiliUsesNativeMetal(void) {
    id<MTLDevice> device=MTLCreateSystemDefaultDevice();
    Class native=objc_getClass("HakiosMetalDevice");
    return native && device && [device isKindOfClass:native];
}
