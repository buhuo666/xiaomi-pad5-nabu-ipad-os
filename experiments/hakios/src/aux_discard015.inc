// A single, synchronous sysmem draw into the observed three-attachment shape.
// Check every bound resource, including unused slots. The non-surface, non-
// buffer-backed R32 allocation is essential: two imports can have different VAs.
static bool aux015Eligible(const Program& p, const RenderPass& rp, const Draw& d,
                           const Bindings& vs, const Bindings& fs, unsigned &reason) {
    const Texture *t=rp.more[1].texture, *a=rp.color0, *b=rp.more[0].texture;
    reason=2;
    if(!t||!a||!b||rp.depth||rp.stencil||d.indirect||d.visibilityMode||d.visibility||
       d.primitive!=Primitive::kTriangle||d.vertexCount!=6||d.instanceCount!=1||
       rp.load!=LoadAction::kLoad||rp.store!=StoreAction::kStore||
       rp.more[0].load!=LoadAction::kDontCare||rp.more[0].store!=StoreAction::kDontCare||
       rp.more[1].load!=LoadAction::kClear||rp.more[1].store!=StoreAction::kDontCare||
       rp.level||rp.slice||rp.more[0].level||rp.more[0].slice||rp.more[1].level||rp.more[1].slice)return false;
    reason=3;if(t->surface()||t->overBufferRows()||!t->buffer()->bo().allocatedHere015()||t->gpuAddress()!=t->buffer()->gpuAddress())return false;
    reason=4;if(t->format()!=PixelFormat::kR32Float||a->format()!=PixelFormat::kBGRA8Unorm||b->format()!=PixelFormat::kBGRA8Unorm)return false;
    reason=5;if(p.fs.fbRead||render::drawnAttachments(p,rp)!=1)return false;
    reason=6;if(p.vs.k.numSsbos||p.fs.k.numSsbos||p.vs.k.numIbos||p.fs.k.numIbos)return false;
    reason=7;
    for(unsigned i=2;i<kMaxColorOutputs-1;i++)if(rp.more[i].texture)return false;
    for(const Texture* x:{a,b,t})if(x->type()!=TextureType::k2D||x->width()!=2560||x->height()!=1024||
        x->levels()!=1||x->samples()!=1||x->compressed()||x->staging())return false;
    auto overlaps=[&](const Buffer* x){
        if(!x)return false;
        const Buffer* y=t->buffer().get();
        if(x==y||x->bo().handle()==y->bo().handle())return true;
        const uint64_t l=x->gpuAddress(),r=y->gpuAddress();
        return l<=r ? r-l<x->bo().size() : l-r<y->bo().size();
    };
    reason=8;if(overlaps(a->buffer().get())||overlaps(b->buffer().get())||overlaps(d.indexBuffer))return false;
    for(const auto *s:{&p.vs.k,&p.fs.k})for(unsigned i=0;i<s->numTextureSlots&&i<kMaxTextureSlots;i++)
        if(s->textures[i].fbTarget)return false;
    reason=9;for(const Bindings* bindings:{&vs,&fs}){
        for(const auto& x:bindings->buffers)if(overlaps(x.buffer))return false;
        for(const Texture* x:bindings->textures)if(x&&(overlaps(x->buffer().get())||
            (x->staging()&&overlaps(x->staging()->buffer().get()))))return false;
    }
    reason=10;return true;
}
