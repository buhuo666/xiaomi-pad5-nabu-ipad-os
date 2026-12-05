// Selection metadata only. Never changes coverage, shaders, commands or resource synchronization.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
namespace quad053 {
struct Span {const void* data=nullptr;uint64_t bytes=0;};
// The observed inputs are indexed float4 quads. Unknown layouts stay in the old class.
inline uint64_t classify(Span vertices,uint64_t offset,uint32_t stride,Span indices,uint64_t indexOffset,uint32_t indexType,int32_t baseVertex,double viewportW,double viewportH){
 if(!vertices.data||!indices.data||stride<16||stride>4095||indexType>1||baseVertex<0||!std::isfinite(viewportW)||!std::isfinite(viewportH)||viewportW<=0||viewportH<=0)return 0;
 uint32_t ix[6]={};const unsigned size=indexType?4:2;
 if(indexOffset>indices.bytes||indices.bytes-indexOffset<6*size)return 0;
 for(unsigned i=0;i<6;i++)memcpy(&ix[i],static_cast<const uint8_t*>(indices.data)+indexOffset+i*size,size);
 uint32_t first=*std::min_element(ix,ix+6);if(first>UINT32_MAX-3)return 0;
 unsigned seen=0;for(auto x:ix){if(x<first||x-first>3)return 0;seen|=1u<<(x-first);}if(seen!=15)return 0;
 // Two triangles covering the four corners; repeated/degenerate triangles remain unclassified.
 if(ix[0]==ix[1]||ix[1]==ix[2]||ix[0]==ix[2]||ix[3]==ix[4]||ix[4]==ix[5]||ix[3]==ix[5])return 0;
 const uint64_t vertex=uint64_t(first)+uint32_t(baseVertex),tail=(vertex+3)*stride;
 if(offset>vertices.bytes||tail>vertices.bytes-offset||vertices.bytes-offset-tail<16)return 0;
 float p[4][4];for(unsigned i=0;i<4;i++)memcpy(p[i],static_cast<const uint8_t*>(vertices.data)+offset+(vertex+i)*stride,16);
 float lo[2]={p[0][0],p[0][1]},hi[2]={lo[0],lo[1]};
 for(unsigned i=0;i<4;i++){
  for(float x:p[i])if(!std::isfinite(x)||std::abs(x)>1048576.f)return 0;
  if(p[i][2]!=p[0][2]||p[i][3]!=p[0][3]||p[i][3]==0)return 0;
  for(unsigned j=0;j<2;j++){lo[j]=std::min(lo[j],p[i][j]);hi[j]=std::max(hi[j],p[i][j]);}
 }
 if(!(hi[0]>lo[0]&&hi[1]>lo[1]))return 0;
 unsigned corners=0;
 for(auto&v:p){if((v[0]!=lo[0]&&v[0]!=hi[0])||(v[1]!=lo[1]&&v[1]!=hi[1]))return 0;corners|=1u<<((v[0]==hi[0]?1:0)|(v[1]==hi[1]?2:0));}
 if(corners!=15)return 0;
 // 1/8 viewport buckets distinguish narrow/full quads without hashing animated translations,
 // buffer addresses, unused vertex padding or texture contents. This is not a projected-area proof.
 auto bucket=[](double extent,double viewport){return uint64_t(std::clamp(std::ceil(extent/viewport*8.),1.,255.));};
 return 0x5130353300000000ull|(bucket(double(hi[0])-lo[0],viewportW)<<8)|bucket(double(hi[1])-lo[1],viewportH);
}
}
