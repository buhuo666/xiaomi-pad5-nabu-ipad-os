// SPDX-License-Identifier: MIT
#include "detail_profile.hpp"
#include "hakios-metal/command.hpp"
#include "hakios-metal/texture.hpp"
#include <algorithm>
#include <cstring>
#include <mutex>
namespace hackios_detail {
using namespace hakios::metal;
std::atomic<const CommandBuffer*> selected{nullptr};
namespace {
std::mutex lock;
std::unique_ptr<Snapshot> current;
struct Key {const uint32_t *vs,*fs;uint32_t vn,fn;};
std::vector<Key> keys;
uint64_t pair(uint32_t a,uint32_t b){return uint64_t(a)<<32|b;}
void row(uint8_t type,uint32_t group,uint32_t field,uint64_t b) {
    if(current->rows.size()>=kMaxRows){current->flags|=kTruncated;return;}
    current->rows.push_back({uint64_t(type)<<56|uint64_t(group&0xffff)<<32|field,b});
}
uint64_t hash(const uint32_t* p,uint32_t n) {
    uint64_t h=14695981039346656037ull;
    for(uint32_t i=0;i<n;i++)for(uint32_t j=0;j<4;j++){h^=(p[i]>>(8*j))&255;h*=1099511628211ull;}
    return h;
}
void text(uint8_t type,uint32_t group,const char* name) {
    if(!name)name="";
    size_t n=strnlen(name,96);if(n==96){current->flags|=kNameTruncated;n=95;}
    for(size_t i=0;i<=n;i+=8){uint64_t word=0;size_t len=std::min<size_t>(8,n-i);memcpy(&word,name+i,len);row(type,group,uint32_t(i),word);}
}
uint32_t program(const Program& p) {
    for(size_t i=0;i<keys.size();i++)if(keys[i].vs==p.vs.k.words&&keys[i].fs==p.fs.k.words&&keys[i].vn==p.vs.k.numWords&&keys[i].fn==p.fs.k.numWords)return uint32_t(i);
    if(keys.size()>=kMaxPrograms){current->flags|=kProgramLimit;return 0xffff;}
    uint32_t id=uint32_t(keys.size());keys.push_back({p.vs.k.words,p.fs.k.words,p.vs.k.numWords,p.fs.k.numWords});current->programs++;
    row(30,id,p.fs.k.numWords,hash(p.fs.k.words,p.fs.k.numWords));
    row(31,id,p.vs.k.numWords,hash(p.vs.k.words,p.vs.k.numWords));
    row(32,id,p.fs.k.instrlen,pair(uint32_t(p.fs.k.maxReg+1),uint32_t(p.fs.k.maxHalfReg+1)));
    row(34,id,p.fs.k.numTextureSlots,pair(p.fs.k.pvtmemSize,p.fs.k.samplerMask));
    row(35,id,p.fs.fbRead,pair(p.fs.k.constlen,p.fs.numColorOutputs));
    text(33,id,p.name);text(36,id,p.fs.k.name);text(37,id,p.vs.k.name);
    return id;
}
void textures(uint32_t index,const Kernel& k,const Bindings& b,uint32_t stage) {
    for(uint32_t slot=0;slot<std::min<uint32_t>(k.numTextureSlots,kMaxTextureSlots);slot++){
        const auto& kt=k.textures[slot];uint32_t field=(stage<<16)|slot;
        row(29,index,field,pair(kt.fbTarget,uint32_t(kt.kind)));
        const Texture* t=slot<b.textures.size()?b.textures[slot]:nullptr;
        if(!t)continue;
        row(25,index,field,pair(t->width(),t->height()));
        row(26,index,field,pair(uint32_t(t->format()),t->levels()));
        // Descriptor allocation footprint, NOT measured bytes fetched.
        row(27,index,field,pair(t->info().bytesPerPixel,t->samples()));
        row(28,index,field,t->bytesPerRow());
    }
    for(uint32_t slot=0;slot<b.samplers.size()&&slot<32;slot++)if(b.samplers[slot]&&(k.samplerMask&(1u<<slot)))
        row(38,index,(stage<<16)|slot,pair(b.samplers[slot]->words[0],b.samplers[slot]->words[1]));
}
void attachment(uint32_t pass,uint32_t slot,const Texture* t,uint32_t level,uint32_t slice,LoadAction load,StoreAction store){
    if(!t)return;
    row(11,pass,slot,pair(uint32_t(t->format()),t->info().bytesPerPixel));
    row(12,pass,slot,pair(t->width(),t->height()));
    row(13,pass,slot,uint64_t(load)<<56|uint64_t(store)<<48|uint64_t(t->samples())<<32|t->levels());
    row(14,pass,slot,pair(level,slice));row(15,pass,slot,t->level(level).pitch);
}
}
bool begin(const CommandBuffer* cb,uint32_t generation,uint64_t nowNs){
    if(!cb||!generation)return false;
    std::lock_guard<std::mutex> guard(lock);if(selected.load(std::memory_order_relaxed))return false;
    current=std::make_unique<Snapshot>();current->generation=generation;current->createdNs=nowNs;current->rows.reserve(kMaxRows);keys.clear();keys.reserve(kMaxPrograms);
    selected.store(cb,std::memory_order_release);return true;
}
void draw(const CommandBuffer* cb,uint32_t pass,const Program& p,const RenderPass& target,const Draw& d,const Bindings& vs,const Bindings& fs){
    if(selected.load(std::memory_order_acquire)!=cb)return;
    std::lock_guard<std::mutex> guard(lock);if(selected.load(std::memory_order_relaxed)!=cb)return;
    if(pass>=64){current->flags|=kBadPassIndex;return;}
    if(current->draws>=kMaxDraws){current->flags|=kTruncated;return;}
    uint32_t i=current->draws++,id=program(p),a[4]={};bool area=render::drawArea(target,d,a);
    uint32_t read=0;for(uint32_t j=0;j<std::min<uint32_t>(p.fs.k.numTextureSlots,kMaxTextureSlots);j++)if(p.fs.k.textures[j].fbTarget)read|=1u<<(p.fs.k.textures[j].fbTarget-1);
    uint32_t flags=(p.fs.fbRead?1u:0u)|(p.blend.enabled?2u:0u)|(d.indirect?4u:0u)|(area?8u:0u)|(d.indexBuffer?16u:0u)|uint32_t(p.ssboWrites)<<8;
    row(20,i,pass,pair(id,flags));row(21,i,d.vertexCount,pair(d.instanceCount,uint32_t(d.primitive)));
    row(22,i,a[0],pair(a[1],a[2]));row(23,i,a[3],pair(render::drawnAttachments(p,target),read));
    row(24,i,0,pair(vs.nullMask,fs.nullMask));textures(i,p.vs.k,vs,0);textures(i,p.fs.k,fs,1);
}
void close(const CommandBuffer* cb,uint32_t pass,const RenderPass& target,uint32_t draws,uint32_t fetches,bool gmem){
    if(selected.load(std::memory_order_acquire)!=cb)return;
    std::lock_guard<std::mutex> guard(lock);if(selected.load(std::memory_order_relaxed)!=cb)return;
    if(pass>=64){current->flags|=kBadPassIndex;return;}
    current->passes++;row(10,pass,draws,pair(fetches,gmem));
    attachment(pass,0,target.color0,target.level,target.slice,target.load,target.store);
    for(uint32_t i=1;i<kMaxColorOutputs;i++){auto& a=target.more[i-1];attachment(pass,i,a.texture,a.level,a.slice,a.load,a.store);}
    attachment(pass,8,target.depth,target.depthLevel,target.depthSlice,target.depthLoad,target.depthStore);
    attachment(pass,9,target.stencil,target.depthLevel,target.depthSlice,target.stencilLoad,target.stencilStore);
    render::GmemPlan plan{};std::string why;bool fit=render::gmemPlan(target,&plan,&why);
    row(16,pass,fit,pair(plan.binW,plan.binH));text(17,pass,why.c_str());
}
std::unique_ptr<Snapshot> take(const CommandBuffer* cb){
    if(selected.load(std::memory_order_acquire)!=cb)return {};
    std::lock_guard<std::mutex> guard(lock);if(selected.load(std::memory_order_relaxed)!=cb)return {};
    selected.store(nullptr,std::memory_order_release);keys.clear();return std::move(current);
}
void discard(const CommandBuffer* cb){(void)take(cb);}
}
