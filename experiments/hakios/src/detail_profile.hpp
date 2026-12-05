// SPDX-License-Identifier: MIT
// CPU-only bounded metadata. Never emits or changes a GPU command.
#pragma once
#include <atomic>
#include <cstdint>
#include <memory>
#include <vector>
namespace hakios::metal { class CommandBuffer; struct Program; struct RenderPass; struct Draw; struct Bindings; }
namespace hackios_detail {
struct Row { uint64_t a,b; };
struct Snapshot {
    uint32_t generation=0,draws=0,passes=0,programs=0,flags=0;
    uint64_t createdNs=0;
    std::vector<Row> rows;
};
constexpr uint32_t kMaxRows=8192,kMaxDraws=512,kMaxPrograms=64;
constexpr uint32_t kTruncated=1,kBadPassIndex=2,kProgramLimit=4,kNameTruncated=8;
extern std::atomic<const hakios::metal::CommandBuffer*> selected;
bool begin(const hakios::metal::CommandBuffer*,uint32_t generation,uint64_t nowNs);
void draw(const hakios::metal::CommandBuffer*,uint32_t pass,const hakios::metal::Program&,const hakios::metal::RenderPass&,
          const hakios::metal::Draw&,const hakios::metal::Bindings&,const hakios::metal::Bindings&);
void close(const hakios::metal::CommandBuffer*,uint32_t pass,const hakios::metal::RenderPass&,uint32_t draws,uint32_t fetches,bool gmem);
std::unique_ptr<Snapshot> take(const hakios::metal::CommandBuffer*);
void discard(const hakios::metal::CommandBuffer*);
}
