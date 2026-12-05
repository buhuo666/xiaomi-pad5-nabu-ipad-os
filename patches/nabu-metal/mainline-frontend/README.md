# AdrenoMetal

Metal frontend through metal2vulkan and Turnip.

`unixnu-sm-t733` contains submission, synchronization and memory optimizations
with the system SDR format policy observer. `unixnu-sm-t733-apple3` adds the
Apple3 frontend, compiler and format paths on the same optimization base.

The frontend uses metal2vulkan and Turnip with the kernel GPU interface and selected OS ABI. GPU composition has been verified on sheng with A740.

The SM-T733 bridge targets metal2vulkan development commit
`624bab3918de5b978e1101517abca2b4fa426565`. Its frontend incorporates the import,
heap sizing and command completion fixes from AdrenoMetal
`547312cf58156f7abe5f83a3376a14f5cb157884`. The ordered runtime patch list is
`bridge/patches/series`.

The runtime sends Metal command buffer and encoder identities, render attachment
actions, changed texture bindings and actual draw pipeline identities to Turnip's
bounded GPU capture buffer. Deferred draws retain their Metal identities until
their Vulkan commands are recorded. The driver owns capture control and export;
the fixed metadata layout is documented in [bridge/TRACE_METADATA.md](bridge/TRACE_METADATA.md).
Buffer-to-image copies also record their source and destination handles, regions
and runtime origin. Shadow textures retain their allocation refusal and publish
it in each capture window where they are used, with the texture identity.

The runtime keeps separate buffer and image memory pools for each Vulkan memory
type. Pool growth is serialized independently of existing allocations and
releases. An allocator that waited for growth searches the pool again before
requesting another block; optional reserve work skips a pool already growing.
The bridge's ordered runtime patches apply this behavior after the upstream
pool growth changes.

The memory patches select cached coherent device-local memory for Private resources
and heaps on unified-memory GPUs. Shared storage, including WriteCombined hints,
also prefers cached coherent memory. Memoryless attachments prefer lazy memory,
then cached coherent memory when their backing is allocated eagerly.

The frontend queries Turnip's imported-memory visibility support once per device.
Hardware-coherent submissions retain resource owners without collecting IOSurface
cache-flush ranges. Backends that require frontend cache operations retain that
path.

Resource declarations retain the frontend owners and pass the resource handles,
usage and render stages to the runtime's existing residency tables. Render
barriers and fence stages reach the runtime through the C ABI. Ordinary draws
keep the render pass's attachment ordering; serial compute barriers add no
dependency beyond the dispatch ordering already recorded by the runtime.

The frontend accepts serial and concurrent compute encoders through both
`computeCommandEncoderWithDispatchType:` and `computeCommandEncoderWithDescriptor:`.
The encoder reports its selected dispatch type. Concurrent scope and resource
barriers use the runtime's compute dependencies between the affected dispatches.

The synchronization patch records whether each allocation has a CPU consumer in
its resource identity. Encoder summaries accumulate the actual access stages and
writes to that storage. Submission makes completed GPU writes visible to those
accesses and exports only the host-visible writes to the CPU. Resource
initialization and staged host transfers keep their complete export dependency.
Fixed counters are available through `native_bridge_metal_synchronization_stats`
and the existing telemetry report.

Each no-copy buffer creation compares the current VM objects and offsets behind
its address range with the preceding import. A remapped range tells the runtime
to import the current pages. IOSurface imports remain reusable while their
surface has another local owner; command completion, subsequent imports and
memory pressure release the retained buffers. The import table stores the
surface object retained by that buffer.

Heap size queries use the runtime's device allocation layout. Texture descriptors
carry framebuffer-only, drawable and rotation fields into that layout and the
created texture. Pipeline creation uses the runtime's exact wait policy. Failed
command buffers report Metal error codes and release their runtime resources
when frontend completion is delivered.

Build and interface details: [documentation](https://unixnu.com/drivers/adreno-metal). Component sources and dependencies: [catalog](https://unixnu.com/reference/components).


## Nabu WTH326 r14 interface integration

The iOS 16.5 frontend maps supported resources, encoders, pipeline functions,
argument buffers, reflection and command ordering to the retained runtime. The
protocol/ABI audit includes actual categories and dynamically installed device
queries. Legacy MTLArgument and modern MTLBinding use separate objects to keep
their signedness contracts. Descriptor values, including swizzles, sampler
argument support, tile memory, custom sample positions and rasterization rate
maps, reach the runtime through typed C structures rebuilt with the frontend.

Global trace identities are cached per object and allocated in non-overlapping
blocks by the kernel accelerator property NabuGlobalTraceIDBlockV1. No pointer,
process-local counter or fabricated success substitutes for that service.
Command buffers preserve enqueue order and propagate backend wait failures;
callback re-entry and unretained-reference lifetimes have dedicated host checks.

Mesh factories, ray tracing, parallel render encoding, GPU counter samples,
Metal IO, cross-process shared handles and general function
stitching are explicitly unsupported where the backend cannot satisfy their
contracts. Original framework helpers that depend on Apple's internal C++
function objects are not applied to Rust-backed objects.

Host Vulkan execution and Mac Objective-C runtime checks are separate from
Nabu hardware validation. The revision's inventory, evidence and limits are
recorded under analysis/weather-WTH326/metal-r14 in the device workspace.

## Nabu MTL349-r6 Photos integration

Native Metal libraries and functions retain their original metadata alongside
the existing AIR translation. A scoped original iPadOS 16.5 compiler provides
stitchable-function argument reflection and MSL-to-library compilation; the
resulting archive goes through metal2vulkan and Turnip for GPU execution.
Source compile options and native errors are preserved. CoreImage's original
compiled functions can be imported without substituting filter implementations.

INT350 same-boot testing verified the original portrait kernel, source-compiled
GPU output and seven synthetic CoreImage parameter pairs. The user confirmed
Photos definition, sharpness, tint, temperature, vibrance, saturation, black
point and saving now work. See analysis/integration-INT350/PHOTOS-RESULTS.md.
The bounded follow-up scan recorded three remaining contract defects separately
in analysis/integration-INT350/METAL-SCAN.md; this is not full Metal conformance.

MTL349-r8 repairs those three recorded defects: packed three-component constants,
native specialized function names with their actual AIR symbols, and the private
compute threadgroup memory limit. Nine native-supported vector constant types
execute correctly; two independently specialized aliases link and execute with
distinct results. The private getter and native limits structure now use the
same runtime-derived shared-memory capacity as the public property. See
analysis/integration-INT350/METAL-REPAIRS-r8.md for evidence and scope.
