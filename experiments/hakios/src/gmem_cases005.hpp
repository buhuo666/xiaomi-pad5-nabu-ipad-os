// SPDX-License-Identifier: MIT
#pragma once
#include <algorithm>
#include <cstdint>
#include <stdexcept>
#include <vector>
namespace probe005 {
enum Kind { Flat, Maximum, Copy01, Combine10 };
struct Step { Kind kind; unsigned x, y, w, h; bool visibility = false; };
struct Case { unsigned w, h, blocks; bool fallback; bool auxiliaryLoad = false; };
inline uint32_t rgba(unsigned r,unsigned g,unsigned b) { return 0xff000000u | (r << 16) | (g << 8) | b; }
inline uint32_t rotate(uint32_t a) { return rgba((a >> 8) & 255, a & 255, (a >> 16) & 255); }
inline std::vector<uint32_t> initial(unsigned w,unsigned h) {
    std::vector<uint32_t> out(w*h);
    for (unsigned y=0;y<h;y++) for (unsigned x=0;x<w;x++) out[y*w+x]=rgba((3*x+y)%256,(x+5*y)%256,(7*x+3*y)%256);
    return out;
}
inline std::vector<Step> steps(const Case& c) {
    std::vector<Step> out;
    for (unsigned b=0;b<c.blocks;b++) {
        for (unsigned i=0;i<14;i++) {
            unsigned w=std::max(1u,c.w/(5+i%4)),h=std::max(1u,c.h/(7+i%3));
            unsigned x=(b*317+i*113)%(c.w-w+1),y=(b*193+i*71)%(c.h-h+1);
            out.push_back({i%3==0?Maximum:Flat,x,y,w,h,false});
        }
        // A shared region crosses tile rows/columns at full-screen dimensions.
        unsigned w=std::max(1u,c.w/2),h=std::max(1u,c.h/3);
        unsigned x=(b*157+c.w/4)%(c.w-w+1),y=(b*131+c.h/5)%(c.h-h+1);
        out.push_back({Copy01,x,y,w,h,false});
        out.push_back({Combine10,x,y,w,h,c.fallback && b+1==c.blocks});
    }
    return out;
}
inline std::vector<uint32_t> reference(const Case& c,const std::vector<Step>& work) {
    auto main=initial(c.w,c.h);std::vector<uint32_t> aux(c.w*c.h,0);
    std::vector<uint8_t> valid(c.w*c.h,0);
    for (const Step& s:work) for(unsigned y=s.y;y<s.y+s.h;y++) for(unsigned x=s.x;x<s.x+s.w;x++) {
        const size_t at=y*c.w+x;uint32_t a=main[at];
        if(s.kind==Flat) main[at]=rgba(32,64,128);
        else if(s.kind==Maximum) main[at]=rgba(std::max(32u,(a>>16)&255),std::max(64u,(a>>8)&255),std::max(128u,a&255));
        else if(s.kind==Copy01) { aux[at]=rotate(a);valid[at]=1; }
        else { if(!valid[at]) throw std::runtime_error("undefined auxiliary read in fixture");main[at]=rgba((a>>16)&255,(aux[at]>>16)&255,(aux[at]>>8)&255); }
    }
    return main;
}
}
