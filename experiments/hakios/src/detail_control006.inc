// Included inside pass_profile003's anonymous namespace after its clock/window helpers.
static bool hackiosDetailEnabled() {
    static const bool on=[] {const char* p=getenv("HACKIOS_DETAIL_PROFILE");return p&&!strcmp(p,"1");}();
    return (on && hackiosProfileEnabled()) || webkit014Active();
}
static void hackiosDetailBegin(hakios::metal::CommandBuffer* cb) {
    if(!hackiosDetailEnabled())return;
    const int saved=errno;uint64_t now=hackiosNowNs();auto w=hackiosWindow(now);
    static std::mutex gate;static uint32_t generation=0,phase=255,count=0;static uint64_t next=0;
    std::lock_guard<std::mutex> guard(gate);
    if(w.generation&&now>=w.start&&now<w.deadline){
        const auto choice=hackios006::choose(now,w.start,w.deadline,w.generation);
        const uint32_t current=ab006Enabled()?choice.phase:0;
        if(generation!=w.generation||phase!=current){generation=w.generation;phase=current;count=0;next=0;}
        const bool settled=!ab006Enabled()||(choice.armed&&now>=choice.phaseBegin+hackios006::kSettleNs);
        if(settled&&count<(ab006Enabled()?3u:12u)&&now>=next&&hackios_detail::begin(cb,w.generation,now)){count++;next=now+1000000000ull;}
    }
    errno=saved;
}
static void hackiosDetailEmit(hakios::metal::CommandBuffer& cb,uint64_t sequence,const HackiosWindow& w,uint64_t committed,uint64_t now){
    auto s=hackios_detail::take(&cb);if(!s)return;
    if(s->generation!=w.generation||s->createdNs<w.start||now>w.deadline)return;
    constexpr uint64_t base=0x484d0000;
    const uint64_t n=s->rows.size();
    hackiosMarker(sequence,base,uint64_t(s->generation)<<32|1u,n);
    hackiosMarker(sequence,base+1,committed,now);
    hackiosMarker(sequence,base+2,uint64_t(s->flags)<<32|uint32_t(cb.status()),uint64_t(s->draws)<<32|s->passes);
    hackiosMarker(sequence,base+3,s->programs,s->createdNs);
    uint64_t checksum=14695981039346656037ull;
    for(size_t i=0;i<s->rows.size();i++){
        auto r=s->rows[i];for(uint64_t word:{r.a,r.b})for(unsigned j=0;j<8;j++){checksum^=(word>>(j*8))&255;checksum*=1099511628211ull;}
        hackiosMarker(sequence,base+4+i,r.a,r.b);
    }
    hackiosMarker(sequence,base+4+n,n,checksum);
}
